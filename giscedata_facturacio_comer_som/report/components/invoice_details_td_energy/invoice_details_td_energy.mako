<%page args="id" />
<%import locale
first_pass = True
first_energy_line = True
social_discount = id.get('social_discount_eur_kwh') if id.get('is_social_tariff', False) else None
%>
% if False:
    ${_(u"sense lectura")}
% endif
% for auvi_energy_line_data in id.auvi_energy_lines_data:
    <tr>
    % if first_pass:
        <td class="td_first concepte_td" rowspan="${id.header_multi}">${_(u"Facturació per electricitat utilitzada")}</td>
        <%first_pass = False%>
    % endif
        % if first_energy_line:
            % if auvi_energy_line_data.get('has_discount', False):
                <td class="detall_td">${_(u"Electricitat AV utilitzada [kWh] (real) (%s)") % (_(auvi_energy_line_data.origin))}<p class="detall_td_no_bold">${_(u"subjectes a descompte")}</p></td>
            % else:
                <td class="detall_td">${_(u"Electricitat AV utilitzada [kWh] (real) (%s)") % (_(auvi_energy_line_data.origin))}</td>
            % endif
            <%first_energy_line = False%>
        % else:
            % if auvi_energy_line_data.get('has_discount', False):
                <td class="detall_td">${_(u"Electricitat AV utilitzada [kWh] (real)")}<p class="detall_td_no_bold">${_(u"subjectes a descompte")}</p></td>
            % else:
                <td class="detall_td">${_(u"Electricitat AV utilitzada [kWh] (real)")}</td>
            % endif
        % endif
        % for p in id.showing_periods:
            <% pAuvi = "Linia energia autoconsumida " + p %>
            % if pAuvi in auvi_energy_line_data:
                <td>${_(u"%s") %(locale.str(locale.atof(formatLang(auvi_energy_line_data[pAuvi]["quantity"], digits=3))))}</td>
            % else:
                <td></td>
            % endif
        % endfor
        <td></td>
        % if id.iva_column:
            <td></td>
        % endif
    </tr>
    <tr>
        <td class="detall_td">${_(u"Preu energia AV [€/kWh]")}</td>
        % for p in id.showing_periods:
            <% pAuvi = "Linia energia autoconsumida " + p %>
            % if pAuvi in auvi_energy_line_data:
                <td>${_(u"%s") %(locale.str(locale.atof(formatLang(auvi_energy_line_data[pAuvi]["price_unit_multi"], digits=6))))}</td>
            % else:
                <td></td>
            % endif
        % endfor
        <td></td>
        % if id.iva_column:
            <td></td>
        % endif
    </tr>
    <tr class="tr_bold">
        <td class="detall_td">${_(u"kWh x €/kWh (del %s al %s)") % (auvi_energy_line_data.date_from, auvi_energy_line_data.date_to)}</td>
        % for p in id.showing_periods:
            <% pAuvi = "Linia energia autoconsumida " + p %>
            % if pAuvi in auvi_energy_line_data:
                <td>${_(u"%s") %(locale.str(locale.atof(formatLang(auvi_energy_line_data[pAuvi]["price_subtotal"], digits=6))))}</td>
            % else:
                <td></td>
            % endif
        % endfor
        <td><span class="subtotal">${_(u"%s €") %(formatLang(auvi_energy_line_data.total))}</span></td>
        % if id.iva_column:
            <td>${_(u"%s") % (auvi_energy_line_data.iva) }</td>
        % endif
    </tr>
% endfor
% for energy_lines_data in id.energy_lines_data:
    <tr>
    % if first_pass:
        <td class="td_first concepte_td" rowspan="${id.header_multi}">${_(u"Facturació per electricitat utilitzada")}</td>
        <%first_pass = False%>
    % endif
        % if first_energy_line:
            % if energy_lines_data.get('has_discount', False):
                <td class="detall_td">${_(u"Electricitat utilitzada [kWh] (%s)") % (_(energy_lines_data.origin))}<p class="detall_td_no_bold">${_(u"subjectes a descompte")}</p></td>
            % else:
                <td class="detall_td">${_(u"Electricitat utilitzada [kWh] (%s)") % (_(energy_lines_data.origin))}</td>
            % endif
            <%first_energy_line = False%>
        % else:
            % if energy_lines_data.get('has_discount', False):
                <td class="detall_td">${_(u"Electricitat utilitzada [kWh]")}<p class="detall_td_no_bold">${_(u"subjectes a descompte")}</p></td>
            % else:
                <td class="detall_td">${_(u"Electricitat utilitzada [kWh]")}</td>
            % endif
        % endif
        % for p in id.showing_periods:
            % if p in energy_lines_data:
                <td>${_(u"%s") %(locale.str(locale.atof(formatLang(energy_lines_data[p]["quantity"], digits=3))))}</td>
            % else:
                <td></td>
            % endif
        % endfor
        <td></td>
        % if id.iva_column:
            <td></td>
        % endif
    </tr>
    <tr>
        % if id.get('is_social_tariff', False):
            <td class="detall_td">${_(u"Preu energia amb descompte social aplicat [€/kWh]")}</td>
        % elif id.indexed:
            <td class="detall_td">${_(u"Preu mitjà de l'energia [€/kWh]")}</td>
        % else:
            <td class="detall_td">${_(u"Preu energia [€/kWh]")}</td>
        % endif
        % for p in id.showing_periods:
            % if p in energy_lines_data:
                <td>${_(u"%s") %(locale.str(locale.atof(formatLang(energy_lines_data[p]["price_unit_multi"], digits=6))))}</td>
            % else:
                <td></td>
            % endif
        % endfor
        <td>${"<sup>(3)</sup>" if social_discount is not None else ""}</td>
        % if id.iva_column:
            <td></td>
        % endif
    </tr>
    <tr class="tr_bold">
        <td class="detall_td">${_(u"kWh x €/kWh (del %s al %s)") % (energy_lines_data.date_from, energy_lines_data.date_to)}</td>
        % for p in id.showing_periods:
            % if p in energy_lines_data:
                <td>${_(u"%s €") %(formatLang(energy_lines_data[p]["price_subtotal"]))}</td>
            % else:
                <td></td>
            % endif
        % endfor
        <td><span class="subtotal">${_(u"%s €") %(formatLang(energy_lines_data.total))}</span></td>
        % if id.iva_column:
            <td>${_(u"%s") % (energy_lines_data.iva) }</td>
        % endif
    </tr>
% endfor
% if id.mag_line_data:
    <tr class="tr_bold">
        <td class="detall_td">
            ${_(u"Import de l'energia associada al mecanisme ibèric regulat pel Reial Decret-llei 10/2022, del 13 de maig. (%s kWh x %s €/kWh)") % (
                locale.str(locale.atof(formatLang(id.mag_line_data.quantity, digits=3))),
                locale.str(locale.atof(formatLang(id.mag_line_data.price, digits=6)))
            )}
            ${(" (del %s al %s)") % (id.mag_line_data.date_from, id.mag_line_data.date_to)}
        </td>
        % for p in id.showing_periods:
                <td></td>
        % endfor
        <td><span class="subtotal">${_(u"%s €") % (formatLang(id.mag_line_data.total))}</span></td>
        % if id.iva_column:
            <td>${_(u"%s") % (id.mag_line_data.iva) }</td>
        % endif
    </tr>
% endif
% if id.adjustment_services and not id.get('defer_adjustment_services', False):
    <%include file="/giscedata_facturacio_comer_som/report/components/invoice_details_td_energy/invoice_details_td_adjustment_services.mako" args="adjustment_services=id.adjustment_services, showing_periods=id.showing_periods, iva_column=id.iva_column, description_colspan=2 if first_pass else 1" />
% endif
