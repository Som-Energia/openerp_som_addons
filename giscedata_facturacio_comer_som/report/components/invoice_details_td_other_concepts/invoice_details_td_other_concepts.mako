<%page args="id" />
<%
import locale
first_pass = True
defer_separator = id.last_row == 'compl' and bool(id.get('deferred_adjustment_services'))
TABLA_101 = {
    '06': _(u'Inspecció - Anomalia'),
    '11': _(u'Inspecció - Frau'),
}
%>
% for l in id.bosocial_lines:
    <tr class= "${'last_row' if id.last_row == 'bosocial' else ''}">
        % if first_pass:
            <td class="td_first concepte_td" rowspan="${id.header_multi}">${_(u"Altres conceptes")}</td>
            <%first_pass = False%>
        % endif
        <td class="detall_td" colspan="${id.number_of_columns}">${_(u"Bo social (RD 7/2016 23 desembre) %s dies x %s €/dia") % (int(l['quantity']), locale.str(locale.atof(formatLang(l['price_unit'], digits=3))))}</td>
        <td class="subtotal">${_(u"%s €") % formatLang(l['price_subtotal'])}</td>
        % if id.iva_column:
            <td class="detall_td periods_td">${_(u"%s") % (l['iva']) }</td>
        % endif
    </tr>
% endfor
% for l in id.altres_lines:
    <tr class= "${'last_row' if id.last_row == 'altres' else ''}">
        % if first_pass:
            <td class="td_first concepte_td" rowspan="${id.header_multi}">${_(u"Altres conceptes")}</td>
            <%first_pass = False%>
        % endif
        <td class="detall_td" colspan="${id.number_of_columns}">
            ${l['name']}
            % if l.get('request_code'):
                - ${_(u"Codi sol·licitud %s") % l['request_code']}
            % endif
        </td>
        <td class="subtotal">${_(u"%s €") % formatLang(l['price_subtotal'])}</td>
        % if id.iva_column:
            <td class="detall_td periods_td">${_(u"%s") % (l['iva']) }</td>
        % endif
    </tr>
% endfor
% if 'compl_info' in id and id.compl_info:
    % for block_index, lines_data in enumerate(id.compl_info.energy_lines_data):
        <% block_separator = id.last_row == 'compl' and not (defer_separator and block_index == len(id.compl_info.energy_lines_data) - 1) %>
        <tr >
            <td class="td_first concepte_td" rowspan="3">${_(u"Facturació Complementaria imputada per part de la Distribuïdora")}</td>
            % if lines_data.type == "energia":
                <td class="td_bold detall_td">${_(u"Energia [kWh]")}<br>
            % elif lines_data.type == "reactiva":
                <td class="td_bold detall_td">${_(u"Energia reactiva [kVArh]")}<br>
            % else:  ## lines_data.type == "potencia":
                <td class="td_bold detall_td">${_(u"Potència [kW]")}<br>
            % endif
            ${_(u"Número d'expedient: %s") % id.compl_info.expedient}<br>
            ${_(u"Tipus d'expedient: %s") % TABLA_101[id.compl_info.tipus]}
            </td>
            % for p in id.showing_periods:
                % if p in lines_data:
                    <td>${_(u"%s") %(formatLang(lines_data[p]["quantity"], digits=2))}</td>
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
            <td class="td_bold detall_td">${_(u"Preu [€/%s]") % lines_data.units}</td>
            % for p in id.showing_periods:
                % if p in lines_data:
                    <td>${_(u"%s") %(locale.str(locale.atof(formatLang(lines_data[p]["price_unit_multi"], digits=6))))}</td>
                % else:
                    <td></td>
                % endif
            % endfor
            <td></td>
            % if id.iva_column:
                <td></td>
            % endif
        </tr>
        <tr class="td_bold ${'last_row' if block_separator and lines_data.type == 'reactiva' else ''}">
            <td class="detall_td">${_(u"%s x €/%s (del %s al %s)") % (lines_data.units, lines_data.units, lines_data.data_inici, lines_data.data_fi)}</td>
            % for p in id.showing_periods:
                % if p in lines_data:
                    <td>${_(u"%s €") %(formatLang(lines_data[p]["price_subtotal"]))}</td>
                % else:
                    <td></td>
                % endif
            % endfor
            <td><span class="subtotal">${_(u"%s €") %(formatLang(lines_data.total))}</span></td>
            % if id.iva_column:
                <td>${_(u"%s") % (lines_data.iva) }</td>
            % endif
        </tr>
        %if lines_data.type != "reactiva":
        <tr>
            <td class="td_second concepte_td" rowspan="2">${_(u"Peatges")}</td>
            <td class="td_bold detall_td">${_(u"Preu peatges [€/%s]") % lines_data.units}</td>
            % for p in id.showing_periods:
                % if p in lines_data:
                    <td>${_(u"%s") %(formatLang(lines_data[p]["price_tolls"], digits=6))}</td>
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
            <td class="td_bold detall_td">${_(u"%s x €/%s") % (lines_data.units, lines_data.units)}</td>
            % for p in id.showing_periods:
                % if p in lines_data:
                    <td>${_(u"%s €") %(locale.str(locale.atof(formatLang(lines_data[p]["tolls"], digits=2))))}</td>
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
            <td class="td_third concepte_td" rowspan=2>${_(u"Càrrecs")}</td>
            <td class="td_bold detall_td">${_(u"Preu càrrecs [€/%s]") % lines_data.units}</td>
            % for p in id.showing_periods:
                % if p in lines_data:
                    <td>${_(u"%s") %(formatLang(lines_data[p]["price_charges"], digits=6))}</td>
                % else:
                    <td></td>
                % endif
            % endfor
            <td></td>
            % if id.iva_column:
                <td></td>
            % endif
        </tr>
        <tr class="${'last_row' if block_separator else ''}">
            <td class="td_bold detall_td">${_(u"%s x €/%s") % (lines_data.units, lines_data.units)}</td>
            % for p in id.showing_periods:
                % if p in lines_data:
                    <td>${_(u"%s €") %(locale.str(locale.atof(formatLang(lines_data[p]["charges"], digits=2))))}</td>
                % else:
                    <td></td>
                % endif
            % endfor
            <td></td>
            % if id.iva_column:
                <td></td>
            % endif
        </tr>
        % endif
    % endfor
% endif
% if id.get('deferred_adjustment_services'):
    <%include file="/giscedata_facturacio_comer_som/report/components/invoice_details_td_energy/invoice_details_td_adjustment_services.mako" args="adjustment_services=id.deferred_adjustment_services, showing_periods=id.showing_periods, iva_column=id.iva_column, description_colspan=2, closing_separator=defer_separator" />
% endif
% for l in id.donatiu_lines:
    <tr class= "${'last_row' if id.last_row == 'donatiu' else ''}">
        % if first_pass:
            <td class="td_first concepte_td" rowspan="${id.header_multi}">${_(u"Altres conceptes")}</td>
            <%first_pass = False%>
        % endif
        <td class="detall_td" colspan="${id.number_of_columns}">${_(u"Donatiu voluntari (exempt d'IVA) %s kWh x %s €/kWh") % (formatLang(l['quantity']), formatLang(l['price_unit_multi']))}</td>
        <td class="subtotal">${_(u"%s €") % formatLang(l['price_subtotal'])}</td>
        % if id.iva_column:
            <td></td>
        % endif
    </tr>
% endfor
% for l in id.iese_lines:
    <tr>
        % if id.fiscal_position:
            <td class="td_first concepte_td">${_(u"Impost de l'electricitat")}</td>
            <td class="detall_td" colspan="${id.number_of_columns}">
                % if l.tax_type == '0.5percent':
                    ${_(u"%s € x 0,5%%") % (formatLang(l['base_iese']))}
                    ${_(u"En virtut del Reial Decret-llei 17/2021, del 14 de setembre, l'impost especial sobre l'electricitat aplicable a la factura es troba reduït del 5,11269632% al 0,5%.")}
                % elif l.tax_type == '2.5percent':
                    ${_(u"%s € x 2,5%%") % (formatLang(l['base_iese']))}
                    ${_(u"En virtut del Reial Decret-llei 8/2023, del 27 de desembre, l'impost especial sobre l'electricitat aplicable a la factura es troba reduït del 5,11269632% al 2,5%.")}
                % elif l.tax_type == '3.8percent':
                    ${_(u"%s € x 3,8%%") % (formatLang(l['base_iese']))}
                    ${_(u"En virtut del Reial Decret-llei 8/2023, del 27 de desembre, l'impost especial sobre l'electricitat aplicable a la factura es troba reduït del 5,11269632% al 3,8%.")}
                % elif l.tax_type == '1euroMWh':
                    ${_(u"%s kWh x 0,001 €/kWh (aplicant Art 99.2 de la Llei 28/2014 sense bonificació del 85%%)") % (formatLang(l['base_iese']))}
                % elif l.tax_type == '0.5euroMWh':
                    ${_(u"%s kWh x 0,0005 €/kWh (aplicant Art 99.2 de la Llei 28/2014 sense bonificació del 85%%)") % (formatLang(l['base_iese']))}
                % elif l.tax_type == 'excempcio':
                    ${_(u"%s € x 0,5%%") % (formatLang(l['base_iese']))}
                % elif l.tax_type == '0.5percent2026':
                    ${_(u"%s € x 0,5%%") % (formatLang(l['base_iese']))}
                    ${_(u"En virtut del Reial Decret-llei 7/2026, del 20 de març, l'Impost Especial sobre l'Electricitat aplicat a la factura es troba reduït del 5,11269632% al 0,5%.")}
                % else:
                    ${_(u"%s € x 5,11269%%") % (formatLang(l['base_iese']))}
                % endif
                % if  l.tax_type in ('excempcio', '5.11percent'):
                    %if id.is_excempcio_IE_base:
                        ${_(u" (amb l'exempció del {}% sobre el {}% de Base Imposable IE)").format(
                            formatLang(id.percentatges_exempcio[1] * 100, digits=0),
                            formatLang(id.percentatges_exempcio[0] * 100, digits=2)
                        )}
                    %else:
                        ${_(u" (amb l'exempció del ")} ${id.excempcio})
                    %endif
                % endif
            </td>
            <td class="subtotal">${_(u"%s €") % formatLang(l['tax_amount'])}</td>
            % if id.iva_column:
                <td class="detall_td">${_(u"%s") % (l['iva']) }</td>
            % endif
        % else:
            <td class="td_first concepte_td">${_(u"Impost de l'electricitat")}</td>
            <td class="detall_td" colspan="${id.number_of_columns}">
                % if l.tax_type == '0.5percent':
                    ${_(u"%s € x 0,5%%") % (formatLang(l['base_amount']))}
                    ${_(u"En virtut del Reial Decret-llei 17/2021, del 14 de setembre, l'impost especial sobre l'electricitat aplicable a la factura es troba reduït del 5,11269632% al 0,5%.")}
                % elif l.tax_type == '2.5percent':
                    ${_(u"%s € x 2,5%%") % (formatLang(l['base_amount']))}
                    ${_(u"En virtut del Reial Decret-llei 8/2023, del 27 de desembre, l'impost especial sobre l'electricitat aplicable a la factura es troba reduït del 5,11269632% al 2,5%.")}
                % elif l.tax_type == '3.8percent':
                    ${_(u"%s € x 3,8%%") % (formatLang(l['base_amount']))}
                    ${_(u"En virtut del Reial Decret-llei 8/2023, del 27 de desembre, l'impost especial sobre l'electricitat aplicable a la factura es troba reduït del 5,11269632% al 3,8%.")}
                % elif l.tax_type == '1euroMWh':
                    ${_(u"%s kWh x 0,001 €/kWh (aplicant Art 99.2 de la Llei 28/2014)") % (formatLang(l['base_amount']))}
                % elif l.tax_type == '0.5euroMWh':
                    ${_(u"%s kWh x 0,0005 €/kWh (aplicant Art 99.2 de la Llei 28/2014)") % (formatLang(l['base_amount']))}
                % elif l.tax_type == '0.5percent2026':
                    ${_(u"%s € x 0,5%%") % (formatLang(l['base_amount']))}
                    ${_(u"En virtut del Reial Decret-llei 7/2026, del 20 de març, l'Impost Especial sobre l'Electricitat aplicat a la factura es troba reduït del 5,11269632% al 0,5%.")}
                % else:
                    ${_(u"%s € x 5,11269%%") % (formatLang(l['base_amount']))}
                % endif
            </td>
            <td class="subtotal">${_(u"%s €") % formatLang(l['tax_amount'])}</td>
            % if id.iva_column:
                <td class="detall_td periods_td">${_(u"%s") % (l['iva']) }</td>
            % endif
        % endif
    </tr>
% endfor
% for l in id.lloguer_lines:
    <tr>
        <td class="td_first concepte_td">${_(u"Lloguer de comptador")}</td>
        <td class="detall_td" colspan="${id.number_of_columns}">${_(u"%s dies x %s €/dia") % (int(l['quantity']), locale.str(locale.atof(formatLang(l['price_unit'], digits=6))))}</td>
        <td class="subtotal">${_(u"%s €") % formatLang(l['price_subtotal'])}</td>
        % if id.iva_column:
            <td class="detall_td periods_td">${_(u"%s") % (l['iva']) }</td>
        % endif
    </tr>
% endfor
% for l in id.iva_lines:
    <tr>
        <td class="td_first concepte_td">${l['name']}</td>
        <td class="detall_td" colspan="${id.number_of_columns}">${_(u"%s € ") % (formatLang(l['base']))}${_(u"(BASE IMPOSABLE)")}
        %if l.disclaimer_21_to_5:
            ${_(u"En virtut del Reial Decret-llei 12/2021, del 24 de juny, l'IVA aplicable a la factura es troba reduït del 21% al 5%.")}
        %elif l.disclaimer_21_to_10:
            ${_(u"En virtut del Reial Decret-llei 10/2026, del 28 d'abril, l’IVA aplicat a la factura es troba reduït del 21% al 10%.")}
        %endif
        </td>
        <td class="subtotal">${_(u"%s €") % formatLang(l['amount'])}</td>
        % if id.iva_column:
            <td></td>
        % endif
    </tr>
% endfor
% for l in id.igic_lines:
    <tr>
        <td class="td_first concepte_td">${l['name']}</td>
        <td class="detall_td" colspan="${id.number_of_columns}">${_(u"%s € ") % (formatLang(l['base']))}${_(u"(BASE IMPOSABLE)")}</td>
        <td class="subtotal">${_(u"%s €") % formatLang(l['amount'])}</td>
        % if id.iva_column:
            <td></td>
        % endif
    </tr>
% endfor
