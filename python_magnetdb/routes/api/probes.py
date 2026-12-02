import json
from typing import List

from django.core.paginator import Paginator
from django.db import IntegrityError
from django.db.models import Q
from fastapi import APIRouter, Query, HTTPException, Depends, UploadFile
from fastapi import Response
from fastapi.params import Form, File

from .serializers import model_serializer
from ...dependencies import get_user
from ...models import Magnet, Part, Probe, AuditLog
from ...models.probe import ProbeType

router = APIRouter()


def _parse_points(points: str) -> list:
    """Parse a JSON list of [x, y, z] points, raising HTTP 422 if malformed."""
    try:
        values = json.loads(points)
    except json.JSONDecodeError:
        raise HTTPException(status_code=422, detail="Points must be a JSON list of [x, y, z].")
    if not isinstance(values, list) or not all(
        isinstance(p, list) and len(p) == 3
        and all(isinstance(c, (int, float)) and not isinstance(c, bool) for c in p)
        for p in values
    ):
        raise HTTPException(status_code=422, detail="Points must be a JSON list of [x, y, z].")
    return values


def _check_lengths(labels: list, points: list) -> None:
    """Raise HTTP 422 if labels and points differ in length."""
    if len(labels) != len(points):
        raise HTTPException(
            status_code=422,
            detail=f"labels ({len(labels)}) and points ({len(points)}) must have the same length.",
        )


def _save(probe: Probe) -> None:
    """Save a probe, raising HTTP 422 on a duplicate name."""
    try:
        probe.save()
    except IntegrityError as e:
        raise HTTPException(status_code=422, detail="Name already taken.") if 'probes_name_key' in str(e) else e


@router.get("/api/probes")
def index(user=Depends(get_user('read')), page: int = 1, per_page: int = Query(default=25, lte=100),
          query: str = Query(None), sort_by: str = Query("name"), sort_desc: bool = Query(False),
          type: List[str] = Query(default=None, alias="type[]")):
    db_query = Probe.objects
    if type is not None and len(type) > 0:
        db_query = db_query.filter(type__in=type)
    if query is not None and query.strip() != '':
        db_query = db_query.filter(Q(name__icontains=query))
    if sort_by is not None:
        order_field = f"-{sort_by}" if sort_desc else sort_by
        db_query = db_query.order_by(order_field)
    paginator = Paginator(db_query.all(), per_page)
    items = [model_serializer(site) for site in paginator.get_page(page).object_list]
    return {
        "current_page": page,
        "last_page": paginator.num_pages,
        "total": paginator.count,
        "items": items,
    }


@router.post("/api/probes")
def create(
    user=Depends(get_user('create')),
    name: str = Form(...),
    description: str = Form(None),
    type: ProbeType = Form(...),
    labels: List[str] = Form(..., alias="labels[]"),
    points: str = Form(...),
    magnet_id: str = Form(...),
    metadata: str = Form('{}')
):
    points = _parse_points(points)
    _check_lengths(labels, points)

    magnet = Magnet.objects.filter(id=magnet_id).first()
    if not magnet:
        raise HTTPException(status_code=404, detail="Magnet not found")

    probe = Probe(
        name=name,
        description=description,
        type=type,
        labels=labels,
        magnet=magnet,
        points=points,
        metadata=json.loads(metadata)
    )
    _save(probe)
    AuditLog.log(user, "probe created", resource=probe)
    return model_serializer(probe)




@router.get("/api/probes/{id}")
def show(id: int, user=Depends(get_user('read'))):
    probe = Probe.objects\
        .select_related('magnet')\
        .filter(id=id).first()
    if not probe:
        raise HTTPException(status_code=404, detail="probe not found")

    return model_serializer(probe)


@router.patch("/api/probes/{id}")
def update(
    id: int, user=Depends(get_user('update')),
    name: str = Form(...),
    description: str = Form(None),
    type: ProbeType = Form(...),
    labels: List[str] = Form(None, alias="labels[]"),
    points: str = Form(None),
    magnet_id: str = Form(None),
    metadata: str = Form(None),
):
    probe = Probe.objects \
        .select_related('magnet') \
        .filter(id=id).first()
    if not probe:
        raise HTTPException(status_code=404, detail="probe not found")

    if points is not None:
        points = _parse_points(points)
    _check_lengths(
        labels if labels is not None else probe.labels,
        points if points is not None else probe.points,
    )

    if magnet_id is not None:
        magnet = Magnet.objects.filter(id=magnet_id).first()
        if not magnet:
            raise HTTPException(status_code=404, detail="Magnet not found")
        probe.magnet = magnet

    probe.name = name
    probe.description = description
    probe.type = type
    if metadata is not None:
        probe.metadata = json.loads(metadata)
    if labels is not None:
        probe.labels = labels
    if points is not None:
        probe.points = points
    _save(probe)
    AuditLog.log(user, "probe updated", resource=probe)
    return model_serializer(probe)



@router.delete("/api/probes/{id}")
def destroy(id: int, user=Depends(get_user('delete'))):
    probe = Probe.objects.filter(id=id).first()
    if not probe:
        raise HTTPException(status_code=404, detail="probe not found")

    probe.delete()
    AuditLog.log(user, "probe deleted", resource=probe)
    return model_serializer(probe)
