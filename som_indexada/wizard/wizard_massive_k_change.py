# -*- coding: utf-8 -*-
from __future__ import absolute_import, unicode_literals

from osv import osv, fields
from six import PY2, text_type
from six.moves import cStringIO as StringIO
from datetime import timedelta, date
import csv
import base64
import math


class WizardMassiveKChange(osv.osv_memory):
    _name = "wizard.massive.k.change"

    def _default_process_type(self, cursor, uid, context=None):
        process_type = "massive_k_change"
        if context:
            process_type = context.get("process_type", "massive_k_change")
        return process_type

    def _get_result_from_csv(self, csv_file):
        reader = csv.reader(csv_file)
        lines = list(reader)
        first_line = 0
        header = []
        if len(lines) > 0 and not lines[0][0].isdigit():
            if ";" in lines[0][0]:
                header = lines[0][0].split(";")
            else:
                header = lines[0]
            first_line = 1

        item_list = []
        result = {}
        for line in lines[first_line:]:
            if ";" in line[0]:
                line = line[0].split(";")
            item_list.append(line[0])
            if not header:
                continue
            i = 1
            result_extra_info = {}
            for column in line[1:]:
                result_extra_info[header[i]] = int(column) if column.isdigit() else column
                i += 1
            if result_extra_info:
                result[line[0]] = result_extra_info
        return item_list, result

    def change_k_from_csv(self, cursor, uid, ids, context=None):  # noqa: C901
        if context is None:
            context = {}

        wiz_og = self.browse(cursor, uid, ids[0], context=context)
        polissa_obj = self.pool.get("giscedata.polissa")
        sw_obj = self.pool.get("giscedata.switching")
        ir_model_data = self.pool.get("ir.model.data")

        failed_polisses = []
        inexistent_polisses = []
        csv_content = base64.b64decode(wiz_og.csv_file)
        if not PY2:
            csv_content = csv_content.decode('utf-8-sig')
        csv_file = StringIO(csv_content)
        item_list, result = self._get_result_from_csv(csv_file)

        if result:
            for polissa_name in item_list:
                polissa_id = polissa_obj.search(cursor, uid, [("name", "=", polissa_name)])
                if not polissa_id:
                    inexistent_polisses.append(polissa_name)
                    continue
                polissa = polissa_obj.browse(cursor, uid, polissa_id)[0]
                try:
                    # Validations before creating new modcon
                    if polissa.state != "activa":
                        failed_polisses.append(polissa.name)
                        continue
                    prev_modcon = polissa.modcontractuals_ids[0]
                    if prev_modcon.state == "pendent":
                        failed_polisses.append(polissa.name)
                        continue
                    res = sw_obj.search(
                        cursor,
                        uid,
                        [
                            ("polissa_ref_id", "=", polissa.id),
                            ("state", "in", ["open", "draft", "pending"]),
                            ("proces_id.name", "!=", "R1"),
                        ],
                    )
                    if res:
                        failed_polisses.append(polissa.name)
                        continue
                    # Create new modcon
                    if wiz_og.pending_modcon:
                        data_activacio = date.today() + timedelta(days=1)
                    else:
                        data_activacio = date.today()
                    vals_mod = result[polissa.name]
                    if wiz_og.update_pricelist:
                        if (
                            polissa.cups.id_municipi.subsistema_id.code in
                            ['TF', 'PA', 'LG', 'HI', 'GC', 'FL', 'TG']
                        ):
                            pricelist_id = ir_model_data.get_object_reference(
                                cursor, uid, "som_indexada",
                                "pricelist_indexada_empresa_canaries_non_standard_2024"
                            )[1]
                        elif polissa.cups.id_municipi.subsistema_id.code in ['IF', 'MM', 'SB']:
                            pricelist_id = ir_model_data.get_object_reference(
                                cursor, uid, "som_indexada",
                                "pricelist_indexada_empresa_balears_non_standard_2024"
                            )[1]
                        else:
                            pricelist_id = ir_model_data.get_object_reference(
                                cursor, uid, "som_indexada",
                                "pricelist_indexada_empresa_peninsula_non_standard_2024"
                            )[1]
                        vals_mod['llista_preu'] = pricelist_id
                    polissa.send_signal("modcontractual")
                    polissa_obj.write(cursor, uid, polissa_id[0], vals_mod, context=context)
                    wz_crear_mc_obj = self.pool.get("giscedata.polissa.crear.contracte")
                    ctx = {"active_id": polissa_id[0]}
                    if wiz_og.modcon_actual:
                        params = {
                            "duracio": "actual",
                        }
                    else:
                        params = {
                            "duracio": "nou",
                            "accio": "nou",
                        }
                    wiz_id = wz_crear_mc_obj.create(cursor, uid, params, context=ctx)
                    wiz = wz_crear_mc_obj.browse(cursor, uid, [wiz_id])[0]
                    res = wz_crear_mc_obj.onchange_duracio(
                        cursor, uid, [wiz.id], str(data_activacio), wiz.duracio, context=ctx
                    )
                    if wiz_og.modcon_actual:
                        wiz.write(
                            {
                                "data_inici": str(data_activacio),
                                "data_final": str(data_activacio + timedelta(days=364)),
                            }
                        )
                        wiz.action_crear_contracte()
                    else:
                        if res.get("warning", False):
                            polissa.send_signal("undo_modcontractual")
                            raise osv.except_osv("Error", res["warning"])
                        else:
                            wiz.write(
                                {
                                    "data_inici": str(data_activacio),
                                    "data_final": str(data_activacio + timedelta(days=364)),
                                }
                            )
                            wiz.action_crear_contracte()
                except Exception:
                    polissa.send_signal("undo_modcontractual")
                    failed_polisses.append(polissa.name)

        info = ""

        if inexistent_polisses:
            info = "Les pòlisses següents no existeixen: {}".format(str(inexistent_polisses))
        if failed_polisses:
            info += "\nLes pòlisses següents han fallat: {}".format(str(failed_polisses))
        if not inexistent_polisses and not failed_polisses:
            info = "Procés acabat correctament!"

        wiz_og.write({"state": "end", "info": info})

        return True

    def _get_k_versions_from_csv(self, content):
        """Parse a campaign CSV. Both F columns are stored unchanged in EUR/MWh."""
        try:
            text = content.decode('utf-8-sig')
            delimiter = ';' if ';' in text.splitlines()[0] else ','
            reader = csv.reader(
                StringIO(text.encode('utf-8') if PY2 else text),
                delimiter=str(delimiter), strict=True
            )
            header = next(reader)
            header = [value.strip() for value in header]
            if len(header) != 3 or header[1:] != ['F_actual', 'F_nova']:
                raise ValueError()
        except (UnicodeError, csv.Error, StopIteration, IndexError, ValueError):
            raise osv.except_osv(
                "CSV incorrecte",
                "Cal una capçalera Contracte,F_actual,F_nova i un fitxer UTF-8. "
                "Les F s'han d'indicar en €/MWh."
            )
        rows = []
        seen = set()
        try:
            for row in reader:
                line = reader.line_num
                values = [value.decode('utf-8').strip() if PY2 else value.strip()
                          for value in row]
                if not any(values):
                    continue
                if len(values) != 3 or not values[0] or values[0] in seen:
                    raise ValueError("Línia {}: identificador buit, repetit o columnes incorrectes."
                                     .format(line))
                try:
                    factors = [float(value.replace(',', '.')) for value in values[1:]]
                    if any(math.isnan(value) or math.isinf(value) for value in factors):
                        raise ValueError()
                except ValueError:
                    raise ValueError(
                        "Línia {}: F_actual i F_nova han de ser nombres finits en €/MWh.".format(
                            line)
                    )
                seen.add(values[0])
                rows.append({
                    'identifier': values[0], 'k_old': factors[0], 'k_new': factors[1],
                })
        except (UnicodeError, csv.Error, ValueError) as error:
            raise osv.except_osv("CSV incorrecte", text_type(error))
        if not rows:
            raise osv.except_osv("CSV incorrecte", "El CSV no conté registres per importar.")
        return rows

    def import_k_from_csv(self, cursor, uid, ids, context=None):
        context = dict(context or {})
        wiz_og = self.browse(cursor, uid, ids[0], context=context)
        polissa_obj = self.pool.get("giscedata.polissa")
        res_partner_obj = self.pool.get("res.partner")
        k_change_obj = self.pool.get("som.polissa.k.change")
        rows = self._get_k_versions_from_csv(base64.b64decode(wiz_og.csv_file))

        # Resolve every identifier before replacing any existing campaign data.
        records = []
        for row in rows:
            identifier = row['identifier']
            partner_ids = res_partner_obj.search(cursor, uid, [('vat', '=', identifier)])
            polissa_ids = polissa_obj.search(cursor, uid, [('name', '=', identifier)])
            if len(partner_ids) + len(polissa_ids) != 1:
                raise osv.except_osv(
                    "CSV incorrecte",
                    "L'identificador {} no existeix o correspon a més d'un registre."
                    .format(identifier)
                )
            values = {'k_old': row['k_old'], 'k_new': row['k_new']}
            if polissa_ids:
                values['polissa_id'] = polissa_ids[0]
            else:
                values['partner_id'] = partner_ids[0]
            records.append(values)

        savepoint = 'som_import_k_versions'
        cursor.savepoint(savepoint)
        try:
            old_ids = k_change_obj.search(cursor, uid, [])
            k_change_obj.unlink(cursor, uid, old_ids)
            for values in records:
                k_change_obj.create(cursor, uid, values)
            k_change_obj.calculate_multipunt_values(cursor, uid, context=dict(context))
            wiz_og.write({
                'state': 'end',
                'info': "S'han carregat {} registres correctament! "
                        "F en €/MWh.".format(len(records)),
            })
        except Exception:
            cursor.rollback(savepoint)
            raise
        finally:
            cursor.release(savepoint)
        return True

    _columns = {
        "state": fields.selection(
            [("init", "Init"), ("end", "End")],
            "State",
        ),
        "name": fields.char("Filename", size=256),
        "csv_file": fields.binary(
            "CSV File", required=True, help=(u"CSV amb les pòlisses a canviar la K")
        ),
        "info": fields.text("Description"),
        "process_type": fields.selection(
            [
                ("massive_k_change", "Massive K change"),
                ("import_k_version", "Import K vesrions"),
            ],
            "Process type",
            required=True,
        ),
        "pending_modcon": fields.boolean("Modcon pendent"),
        "update_pricelist": fields.boolean("Actualitzar llista de preus"),
        "modcon_actual": fields.boolean("Utilitza la modcon Actual"),
    }

    _defaults = {
        "state": lambda *a: "init",
        "process_type": _default_process_type,
        "pending_modcon": lambda *a: False,
        "update_pricelist": lambda *a: False,
        "modcon_actual": lambda *a: False,
    }


WizardMassiveKChange()
