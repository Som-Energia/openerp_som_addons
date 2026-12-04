# -*- coding: utf-8 -*-
from __future__ import absolute_import

import hashlib
import json
from uuid import uuid4

from osv import fields, osv
from six import integer_types, text_type
from tools.translate import _

MAX_INVOICES = 12
DISPLAY_FIELDS = [
    "number", "data_inici", "data_final", "amount_total", "original_journal", "date_due",
]


def grid_columns():
    columns = {}
    for slot in range(1, MAX_INVOICES + 1):
        prefix = "slot_%02d_" % slot
        columns.update({
            prefix + "number": fields.char("Invoice", size=64, readonly=True),
            prefix + "data_inici": fields.date("Billing start", readonly=True),
            prefix + "data_final": fields.date("Billing end", readonly=True),
            prefix + "amount_total": fields.float("Amount", digits=(16, 2), readonly=True),
            prefix + "original_journal": fields.char("Original journal", size=256, readonly=True),
            prefix + "date_due": fields.date("Current due date", readonly=True),
            prefix + "nova_data": fields.date("New due date"),
        })
    return columns


class WizardModificarDataVencBulk(osv.osv_memory):
    _name = "wizard.modificar.data.venc.bulk"

    def _source_rows(self, cursor, uid, factura_ids, context=None):
        if (not isinstance(factura_ids, (list, tuple)) or not factura_ids
                or any(not isinstance(item, integer_types) or isinstance(item, bool)
                       for item in factura_ids)
                or len(set(factura_ids)) != len(factura_ids)):
            raise osv.except_osv(
                _(u"Selecció invàlida"), _(u"Seleccioneu factures sense duplicats.")
            )
        if len(factura_ids) > MAX_INVOICES:
            raise osv.except_osv(
                _(u"Selecció invàlida"), _(u"Seleccioneu com a màxim 12 factures per lot.")
            )
        factura_obj = self.pool.get("giscedata.facturacio.factura")
        for operation in ["read", "write"]:
            factura_obj.check_perm(cursor, uid, operation, raise_exception=True, context=context)
        visible_ids = factura_obj.search(
            cursor, uid, [("id", "in", factura_ids)], context=context
        )
        if set(visible_ids) != set(factura_ids):
            raise osv.except_osv(
                _(u"Selecció invàlida"), _(u"Una factura no existeix o no és accessible.")
            )
        rows = factura_obj.read(cursor, uid, factura_ids, [
            "polissa_id", "number", "data_inici", "data_final",
            "amount_total", "date_due", "journal_id",
        ], context=context)
        contracts = set(row["polissa_id"][0] for row in rows if row["polissa_id"])
        if len(contracts) != 1 or any(not row["polissa_id"] for row in rows):
            raise osv.except_osv(
                _(u"Selecció invàlida"),
                _(u"Totes les factures han de pertànyer al mateix contracte.")
            )
        return sorted(rows, key=lambda row: (
            row["data_inici"] or "", row["data_final"] or "", row["id"]
        ))

    def _context_rows(self, cursor, uid, context):
        if (not context or context.get("active_model", "giscedata.facturacio.factura")
                != "giscedata.facturacio.factura"):
            raise osv.except_osv(
                _(u"Selecció invàlida"), _(u"Seleccioneu factures d'electricitat.")
            )
        return self._source_rows(cursor, uid, context.get("active_ids"), context=context)

    def default_get(self, cursor, uid, fields_list, context=None):
        rows = self._context_rows(cursor, uid, context)
        values = super(WizardModificarDataVencBulk, self).default_get(
            cursor, uid, fields_list, context=context
        )
        journals = set(row["journal_id"][0] if row["journal_id"] else False for row in rows)
        source_values = {
            "polissa_id": rows[0]["polissa_id"][0],
            "selected_factura_ids": [row["id"] for row in rows],
            "journal_id": next(iter(journals)) if len(journals) == 1 else False,
            "use_original_journal": False,
            "selected_count": len(rows),
        }
        source_values.update(self._grid_values(rows))
        values.update(dict(
            (field, value) for field, value in source_values.items() if field in fields_list
        ))
        return values

    def create(self, cursor, uid, vals, context=None):
        rows = self._context_rows(cursor, uid, context)
        grid = self._grid_values(rows)
        if vals.get("grid_revision") and vals["grid_revision"] != grid["grid_revision"]:
            raise osv.except_osv(
                _(u"Selecció modificada"),
                _(u"Torneu a obrir el formulari abans d'editar les dates.")
            )
        requested = self._slot_dates(vals, len(rows))
        values = dict(vals, selected_count=len(rows),
                      polissa_id=rows[0]["polissa_id"][0],
                      selected_factura_ids=[(6, 0, [row["id"] for row in rows])])
        values.update(grid)
        values.update(("slot_%02d_nova_data" % slot, value)
                      for slot, value in requested.items())
        return super(WizardModificarDataVencBulk, self).create(
            cursor, uid, values, context=context
        )

    def write(self, cursor, uid, ids, vals, context=None):
        protected = ["polissa_id", "selected_factura_ids", "grid_order", "grid_revision"]
        protected += ["slot_%02d_%s" % (slot, field)
                      for slot in range(1, MAX_INVOICES + 1) for field in DISPLAY_FIELDS]
        if set(vals).intersection(protected):
            raise osv.except_osv(_(u"Selecció protegida"), _(u"No es pot reassignar la selecció."))
        if "selected_count" in vals:
            for wizard in self.browse(cursor, uid, ids, context=context):
                if vals["selected_count"] != len(wizard.selected_factura_ids):
                    raise osv.except_osv(
                        _(u"Selecció protegida"),
                        _(u"No es pot canviar el nombre de factures seleccionades.")
                    )
        values = dict(vals)
        if any(name.startswith("slot_") for name in vals):
            for wizard in self.browse(cursor, uid, ids, context=context):
                requested = self._slot_dates(vals, len(wizard.selected_factura_ids))
                values.update(("slot_%02d_nova_data" % slot, value)
                              for slot, value in requested.items())
        return super(WizardModificarDataVencBulk, self).write(
            cursor, uid, ids, values, context=context
        )

    def _grid_values(self, rows):
        values = {}
        for slot in range(1, MAX_INVOICES + 1):
            prefix = "slot_%02d_" % slot
            source = rows[slot - 1] if slot <= len(rows) else {}
            for name in DISPLAY_FIELDS:
                if name == "original_journal":
                    journal = source.get("journal_id")
                    value = journal[1] if journal else False
                else:
                    value = source.get(name, False)
                values[prefix + name] = value
            values[prefix + "nova_data"] = False
        values["grid_order"] = json.dumps([row["id"] for row in rows])
        # Detect stale unsaved forms without using client metadata as source identity.
        values["grid_revision"] = hashlib.sha256(
            json.dumps(rows, sort_keys=True).encode("utf-8")
        ).hexdigest()
        return values

    def _slot_dates(self, vals, count):
        requested = {}
        for slot in range(1, MAX_INVOICES + 1):
            name = "slot_%02d_nova_data" % slot
            if name in vals:
                value = vals[name] or False
                if slot > count and value:
                    raise osv.except_osv(
                        _(u"Fila sense ús"), _(u"Aquesta fila no té cap factura seleccionada.")
                    )
                if slot <= count:
                    requested[slot] = value
        return requested

    def _confirmation_rows(self, cursor, uid, wizard, context):
        selected_ids = [factura.id for factura in wizard.selected_factura_ids]
        rows = self._source_rows(cursor, uid, selected_ids, context=context)
        if rows[0]["polissa_id"][0] != wizard.polissa_id.id:
            raise osv.except_osv(
                _(u"Selecció invàlida"), _(u"El contracte seleccionat ha canviat.")
            )
        if context and ("active_ids" in context or "active_model" in context):
            context_rows = self._context_rows(cursor, uid, context)
            if set(row["id"] for row in context_rows) != set(selected_ids):
                raise osv.except_osv(_(u"Selecció invàlida"), _(u"La selecció ha canviat."))
        order = json.loads(wizard.grid_order)
        if len(order) != len(selected_ids) or set(order) != set(selected_ids):
            raise osv.except_osv(_(u"Selecció invàlida"), _(u"L'ordre de les factures ha canviat."))
        requested = self._slot_dates(self.datas[wizard.id], len(order))
        by_id = dict((factura_id, requested.get(index, False))
                     for index, factura_id in enumerate(order, 1))
        return [(by_id[row["id"]], row) for row in rows]

    def _summary_values(self, selected, updated, skipped):
        values = {
            "selected_count": selected, "updated_count": updated,
            "unchanged_count": len(skipped), "state": "end",
        }
        info = [_(u"Seleccionades: %(selected_count)d; actualitzades: %(updated_count)d; "
                  u"sense canvis: %(unchanged_count)d.") % values]
        if not updated:
            info.append(_(u"No hi ha canvis per aplicar."))
        values["info"] = u"\n".join(info + skipped)
        return values

    def _processing_journals(self, cursor, uid, wizard, rows, context=None):
        journals = {}
        for requested_date, source in rows:
            if not requested_date or requested_date == source["date_due"]:
                continue
            if wizard.use_original_journal:
                journal_id = source["journal_id"][0] if source["journal_id"] else False
            else:
                journal_id = wizard.journal_id.id
            journals[source["id"]] = journal_id
        if journals:
            required = set(journals.values())
            visible = self.pool.get("account.journal").search(
                cursor, uid, [("id", "in", list(required))],
                context=dict(context or {}, active_test=False)
            )
            if False in required or set(visible) != required:
                raise osv.except_osv(
                    _(u"Diari obligatori"),
                    _(u"Seleccioneu un diari vàlid per als canvis sol·licitats.")
                )
        return journals

    def modificar(self, cursor, uid, ids, context=None):
        if any(not self.exists(cursor, uid, wizard_id) for wizard_id in ids):
            raise osv.except_osv(_(u"Assistent invàlid"), _(u"L'assistent ja no existeix."))
        factura_obj = self.pool.get("giscedata.facturacio.factura")
        # Validate every selected source before the first accounting operation.
        batches = []
        for wizard in self.browse(cursor, uid, ids, context=context):
            rows = self._confirmation_rows(cursor, uid, wizard, context)
            journals = self._processing_journals(cursor, uid, wizard, rows, context=context)
            batches.append((wizard, rows, journals))
        previous_summaries = self.read(cursor, uid, ids, [
            "state", "info", "selected_count", "updated_count", "unchanged_count",
        ], context=context)
        savepoint = "bulk_due_dates_{}".format(uuid4().hex)
        cursor.savepoint(savepoint)
        summaries = []
        stage = _(u"Preparació del lot")
        try:
            for wizard, rows, journals in batches:
                updated = 0
                skipped = []
                for requested_date, source in rows:
                    if not requested_date:
                        reason = _(u"Sense data nova")
                    elif requested_date == source["date_due"]:
                        reason = _(u"La data nova coincideix amb l'actual")
                    else:
                        stage = _(u"Factura %(invoice)s") % {
                            "invoice": source["number"] or str(source["id"]),
                        }
                        factura_obj.defer_payment(
                            cursor, uid, source["id"],
                            journals[source["id"]], requested_date, context=context
                        )
                        updated += 1
                        continue
                    skipped.append(_("%(invoice)s: %(reason)s") % {
                        "invoice": source["number"] or str(source["id"]), "reason": reason,
                    })
                stage = _(u"Preparació del resum")
                summaries.append((wizard.id, self._summary_values(len(rows), updated, skipped)))
            # Memory rows do not roll back with SQL: never publish mid-processing.
            stage = _(u"Publicació del resum")
            for wizard_id, values in summaries:
                self.write(cursor, uid, [wizard_id], values, context=context)
        except Exception as error:
            cursor.rollback(savepoint=savepoint)
            cursor.release(savepoint)
            # Restore only report fields: native memory is outside SQL rollback.
            for previous in previous_summaries:
                self.datas[previous["id"]].update(dict(
                    (field, value) for field, value in previous.items() if field != "id"
                ))
            # Only claim restoration after SQL and memory cleanup both succeed.
            raise osv.except_osv(
                _(u"El lot ha fallat"),
                _(u"%(stage)s: %(error)s\n"
                  u"S'ha desfet tot el lot; no s'ha modificat cap factura.") % {
                    "stage": stage, "error": text_type(error),
                }
            )
        cursor.release(savepoint)
        return True

    _columns = {
        "grid_order": fields.char("Invoice slot order", size=512, readonly=True),
        "grid_revision": fields.char("Opening revision", size=64, readonly=True),
        "state": fields.selection([("init", "Initial"), ("end", "Done")], "State", readonly=True),
        "info": fields.text("Summary", readonly=True),
        "selected_count": fields.integer("Selected invoices", readonly=True),
        "updated_count": fields.integer("Updated invoices", readonly=True),
        "unchanged_count": fields.integer("Unchanged invoices", readonly=True),
        "polissa_id": fields.many2one("giscedata.polissa", "Contract", readonly=True),
        "selected_factura_ids": fields.many2many(
            "giscedata.facturacio.factura", "bulk_due_date_selection_rel",
            "wizard_id", "factura_id", "Selected invoices", readonly=True
        ),
        "journal_id": fields.many2one("account.journal", "Journal"),
        "use_original_journal": fields.boolean("Use each invoice's original journal"),
    }
    _columns.update(grid_columns())

    _defaults = {
        "use_original_journal": lambda *args: False,
        "state": lambda *args: "init",
        "selected_count": lambda *args: 0,
        "updated_count": lambda *args: 0,
        "unchanged_count": lambda *args: 0,
    }


WizardModificarDataVencBulk()
