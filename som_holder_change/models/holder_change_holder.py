# -*- coding: utf-8 -*-
from __future__ import absolute_import, unicode_literals

from copy import deepcopy

from osv import fields
from . import holder_change_payload


# The received payload is an audit record, not the editable working data.
OWNER_FIELDS = (
    ("titular_nom", "name"),
    ("titular_cognoms", "surname"),
    ("titular_vat", "vat"),
    ("titular_email", "email"),
    ("titular_phone", "phone"),
    ("lang", "lang"),
    ("persona_nom", "proxy_name"),
    ("persona_firmant_vat", "proxy_vat"),
)
ADDRESS_FIELDS = (
    ("titular_nv", "street"),
    ("titular_pnp", "number"),
    ("titular_bq", "block"),
    ("titular_es", "stair"),
    ("titular_pt", "floor"),
    ("titular_pu", "door"),
    ("titular_zip", "postal_code"),
    ("titular_state_id", "state_id"),
    ("titular_id_municipi", "city_id"),
)
HOLDER_FIELDS = frozenset(field for field, key in OWNER_FIELDS + ADDRESS_FIELDS)
IDENTITY_FIELDS = frozenset((
    "titular_nom", "titular_cognoms", "titular_vat",
    "persona_nom", "persona_firmant_vat",
))


def received_owner(payload):
    if payload.get("linked_member") == "already_member":
        return payload.get("resolved_holder", {}).get("contract_owner", {})
    return payload.get("contract_owner", {})


def initial_values(payload):
    owner = deepcopy(received_owner(payload))
    if (payload.get("linked_member") == "already_member" and owner.get("vat")
            and holder_change_payload.is_individual_holder(owner)):
        # ERP names are already formatted as "surnames, name".
        name = owner.get("name", "")
        if "," in name:
            owner["surname"], owner["name"] = [
                part.strip() for part in name.split(",", 1)
            ]
    values = dict((field, owner.get(key, False)) for field, key in OWNER_FIELDS)
    address = owner.get("address", {})
    values.update((field, address.get(key, False)) for field, key in ADDRESS_FIELDS)
    return values


def owner_values(request):
    owner = dict((key, getattr(request, field)) for field, key in OWNER_FIELDS)
    address = {}
    for field, key in ADDRESS_FIELDS:
        value = getattr(request, field)
        if field in ("titular_state_id", "titular_id_municipi"):
            value = value.id if value else False
        address[key] = value
    owner["address"] = address
    return owner


def columns():
    return {
        "titular_nom": fields.char("Holder name / company name", size=256),
        "titular_cognoms": fields.char("Holder surnames", size=256),
        "titular_vat": fields.char("Holder VAT", size=32),
        "titular_email": fields.char("Holder email", size=240),
        "titular_phone": fields.char("Holder phone", size=64),
        "lang": fields.char("Holder language", size=16),
        "persona_nom": fields.char("Representative name", size=256),
        "persona_firmant_vat": fields.char("Representative VAT", size=32),
        "titular_nv": fields.char("Holder street", size=256),
        "titular_pnp": fields.char("Holder street number", size=32),
        "titular_bq": fields.char("Holder block", size=32),
        "titular_es": fields.char("Holder staircase", size=32),
        "titular_pt": fields.char("Holder floor", size=32),
        "titular_pu": fields.char("Holder door", size=32),
        "titular_zip": fields.char("Holder postal code", size=16),
        "titular_state_id": fields.many2one("res.country.state", "Holder province"),
        "titular_id_municipi": fields.many2one("res.municipi", "Holder municipality"),
        "documents_pending": fields.boolean("Documents pending regeneration", readonly=True),
        "holder_edited_by": fields.many2one("res.users", "Holder data edited by", readonly=True),
        "holder_edited_at": fields.datetime("Holder data edited at", readonly=True),
    }
