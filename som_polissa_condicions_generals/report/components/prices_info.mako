<%! from decimal import Decimal %>
<%def name="prices_info(polissa, prices, titular)">
    <%
        if polissa['mode_facturacio_calculat'] == 'atr':
            if titular['lang'] == 'ca_ES':
                if polissa['is_business']:
                    url_tarifes = 'https://www.somenergia.coop/ca/tarifes-llum/empresa-periodes/'
                else:
                    url_tarifes = 'https://www.somenergia.coop/ca/tarifes-llum/domestic-periodes/'
            else:
                if polissa['is_business']:
                    url_tarifes = 'https://www.somenergia.coop/es/tarifas-luz/empresa-periodos/'
                else:
                    url_tarifes = 'https://www.somenergia.coop/es/tarifas-luz/domestico-periodos/'
        else:
            if titular['lang'] == 'ca_ES':
                if polissa['is_business']:
                    url_tarifes = 'https://www.somenergia.coop/ca/tarifes-llum/empresa-indexada/'
                else:
                    url_tarifes = 'https://www.somenergia.coop/ca/tarifes-llum/domestic-indexada/'
            else:
                if polissa['is_business']:
                    url_tarifes = 'https://www.somenergia.coop/es/tarifas-luz/empresa-indexada/'
                else:
                    url_tarifes = 'https://www.somenergia.coop/es/tarifas-luz/domestico-indexada/'
    %>
    <div class="styled_box">
    %for pricelist in prices['pricelists']:
        <% social_discount = pricelist.get('social_discount_eur_kwh') %>
        %if polissa['tarifa'] == "2.0TD":
            <h5> ${_(u"TARIFES D'ELECTRICITAT")} ${pricelist['text_vigencia']}</h5>
        %else:
            <h5> ${_(u"TARIFES D'ELECTRICITAT SENSE IMPOSTOS")} ${pricelist['text_vigencia']}</h5>
        %endif
        <div class="tarifes_electricitat">
            <table class="taula_custom new_taula_custom">
                % if polissa['tarifa'] == "2.0TD":
                    <tr style="background-color: #0fdb46;">
                        <th></th>
                        <th colspan="3">${_(u"Sense impostos")}</th>
                        <th class="divisio_impostos" colspan="3">${_(u"Amb impostos")} ${pricelist['text_impostos']}</th>
                    </tr>
                %endif
                <tr style="background-color: #878787;">
                    <th></th>
                    % if polissa['tarifa'] == "2.0TD":
                        <th>${_(u"Punta")}</th>
                        <th></th>
                        <th>${_(u"Vall")}</th>
                        <th class="divisio_impostos">${_(u"Punta")}</th>
                        <th></th>
                        <th>${_(u"Vall")}</th>
                    % else:
                        <th>P1</th>
                        <th>P2</th>
                        <th>P3</th>
                        <th>P4</th>
                        <th>P5</th>
                        <th>P6</th>
                    % endif
                </tr>
                <tr>
                    <td class="bold">${_(u"Terme potència (€/kW i any)")}</td>
                    %if polissa['tarifa'] == "2.0TD":
                        %if polissa['pricelist']:
                            <td class="center ">
                                <span>${formatLang(pricelist['power_prices_untaxed'][polissa['periodes_potencia'][0]], digits=6)}</span>
                            </td>
                            <td></td>
                            <td class="center">
                                <span>${formatLang(pricelist['power_prices_untaxed'][polissa['periodes_potencia'][1]], digits=6)}</span>
                            </td>
                            <td class="center divisio_impostos">
                                <span>${formatLang(pricelist['power_prices'][polissa['periodes_potencia'][0]], digits=6)}</span>
                            </td>
                            <td></td>
                            <td class="center">
                                <span>${formatLang(pricelist['power_prices'][polissa['periodes_potencia'][1]], digits=6)}</span>
                            </td>
                        %else:
                            %for p in range(0, 6):
                                <td class="">
                                    &nbsp;
                                </td>
                            %endfor
                        %endif
                    %else:
                        %for p in polissa['periodes_potencia']:
                            %if polissa['pricelist']:
                                <td class="center">
                                    <span><span>${formatLang(pricelist['power_prices_untaxed'][p], digits=6)}</span></span>
                                </td>
                            %else:
                                %if prices['dict_preus_tp_potencia']:
                                    <td class="center">
                                        <span><span>${formatLang(prices['dict_preus_tp_potencia'][p], digits=6)}</span></span>
                                    </td>
                                %else:
                                    <td class="">
                                        &nbsp;
                                    </td>
                                %endif
                            %endif
                        %endfor
                        %if len(polissa['periodes_potencia']) < 6:
                            %for p in range(0, 6-len(polissa['periodes_potencia'])):
                                <td class="">
                                    &nbsp;
                                </td>
                            %endfor
                        %endif
                    %endif
                </tr>
            % if polissa['tarifa'] == "2.0TD":
                </table>
                <table class="taula_custom doble_table new_taula_custom">
                    %if not prices['mostra_indexada']:
                        <tr style="background-color: #878787;">
                            <th></th>
                            <th>${_(u"Punta")}</th>
                            <th>${_(u"Pla")}</th>
                            <th>${_(u"Vall")}</th>
                            <th class="divisio_impostos">${_(u"Punta")}</th>
                            <th>${_(u"Pla")}</th>
                            <th>${_(u"Vall")}</th>
                        </tr>
                    %else:
                        %for p in range(0, 7):
                            <th class="">
                                &nbsp;
                            </th>
                        %endfor
                    %endif
            %endif
            %if prices['auvi']:
                <%namespace file="/som_polissa_condicions_generals/report/components/auvi.mako" import="auvi"/>
                ${auvi(polissa, prices, pricelist, True)}
            %endif
                    <tr>
                        <td class="bold">
                            %if prices.get('is_social_tariff'):
                                ${_(u"Preu energia amb descompte social aplicat [€/kWh]")}
                                %if social_discount is not None:
                                    <sup>*</sup>
                                %endif
                            %else:
                                ${_(u"Terme energia (€/kWh)")}
                            %endif
                        </td>
                    %if prices['mostra_indexada']:
                        <td class="center reset_line_height" colspan="6">
                            <span class="normal_font_weight">
                                <b>${_(u"Tarifa indexada")}</b>${_(u"(2) - el preu horari (PH) es calcula d'acord amb la fórmula:")}
                            </span>
                            <br/>
                            <span>${_(u"PH = 1,015 * [(PHM + Pc + SA + Dsv + GdO + POsOm) (1 + Perd) + FE + F] + PTD + CA")}</span>
                        %if polissa['tarifa'] == "2.0TD":
                            </td>
                            </tr>
                            <tr>
                                <td class="bold">${_(u"on la franja de la cooperativa")}</td>
                                <td class="center" colspan="3">
                                        <span class="">${("(F) = %s €/kWh</B>") % formatLang(pricelist.get('coeficient_k_untaxed', prices['coeficient_k_untaxed']), digits=6)}</span>
                                </td>
                                <td class="center divisio_impostos" colspan="3">
                                        <span class="">${("(F) = %s €/kWh</B>") % formatLang(pricelist.get('coeficient_k', prices['coeficient_k']), digits=6)}</span>
                                </td>
                            </tr>
                        %else:
                            <br/>
                            <span class="normal_font_weight">${_(u"on la franja de la cooperativa")}</span>
                            <span>&nbsp;${("(F) = %s €/kWh</B>") % formatLang(pricelist.get('coeficient_k_untaxed', prices['coeficient_k_untaxed']), digits=6)}</span>
                            </td>
                        %endif
                    %else:
                        %if len(polissa['periodes_energia']) < 6:
                            %for p in polissa['periodes_energia']:
                                %if polissa['pricelist'] and not prices['dict_preus_tp_energia']:
                                    <td class="center">
                                        <span class="">${formatLang(pricelist['energy_prices_untaxed'][p], digits=6)}</span>
                                    </td>
                                %else:
                                    %if prices['dict_preus_tp_energia']:
                                        <td class="center">
                                            <span><span>${formatLang(prices['dict_preus_tp_energia'][p], digits=6)}</span></span>
                                        </td>
                                    %else:
                                        <td class="">
                                            &nbsp;
                                        </td>
                                    %endif
                                %endif
                            %endfor
                        %endif
                        <% first_column = True %>
                        %for p in polissa['periodes_energia']:
                            %if polissa['pricelist'] and not prices['dict_preus_tp_energia']:
                                %if polissa['tarifa'] == "2.0TD":
                                    %if first_column:
                                        <td class="center divisio_impostos">
                                            <span class="">${formatLang(pricelist['energy_prices'][p], digits=6)}</span>
                                        </td>
                                        <% first_column = False %>
                                    %else:
                                        <td class="center">
                                            <span class="">${formatLang(pricelist['energy_prices'][p], digits=6)}</span>
                                        </td>
                                    %endif
                                %else:
                                    <td class="center">
                                        <span class="">${formatLang(pricelist['energy_prices_untaxed'][p], digits=6)}</span>
                                    </td>
                                %endif
                            %else:
                                %if prices['dict_preus_tp_energia']:
                                    <td class="center">
                                        <span><span>${formatLang(prices['dict_preus_tp_energia'][p], digits=6)}</span></span>
                                    </td>
                                %else:
                                    <td class="">
                                        &nbsp;
                                    </td>
                                %endif
                            %endif
                        %endfor
                    </tr>
                    %endif
                <!-- INICI Bloc Generationkwh -->
                %if polissa['te_assignacio_gkwh']:
                <tr>
                    <td class="bold">${_(u"(1) GenerationkWh (€/kWh)")}</td>
                    %for p in polissa['periodes_energia']:
                        %if polissa['pricelist']:
                            <td class="center">
                                <span class="">${formatLang(pricelist['generation_prices_untaxed'][p], digits=6)}</span>
                            </td>
                        %else:
                            <td class="">
                                &nbsp;
                            </td>
                        %endif
                    %endfor
                    %if polissa['tarifa'] == "2.0TD":
                        <% first_column = True %>
                        %for p in polissa['periodes_energia']:
                            %if polissa['pricelist']:
                                %if first_column:
                                    <td class="center divisio_impostos">
                                        <span class="">${formatLang(pricelist['generation_prices'][p], digits=6)}</span>
                                    </td>
                                    <% first_column = False %>
                                %else:
                                    <td class="center">
                                        <span class="">${formatLang(pricelist['generation_prices'][p], digits=6)}</span>
                                    </td>
                                %endif
                            %else:
                                <td class="">
                                    &nbsp;
                                </td>
                            %endif
                        %endfor
                    %endif
                </tr>
                %endif
                <!-- FI Bloc Generationkwh -->
                <!-- INICI Bloc Auto -->
                %if polissa['auto'] != '00':
                <tr>
                    <td class="bold">${_(u"Excedents d'autoconsum (€/kWh)")}</td>
                    %if polissa['mode_facturacio_calculat'] == 'index':
                        <td class="center" colspan="6">
                            <span class="normal_font_weight">${_(u"Tarifa indexada(2) - el preu horari de la compensació d'excedents és igual al PHM")}</span>
                        </td>
                    %else:
                        %if polissa['pricelist']:
                            %if polissa['tarifa'] == "2.0TD":
                                <td colspan="3">
                                    <hr class="hr-text" data-content="${formatLang(pricelist['price_auto_untaxed'], digits=6)}"/>
                                </td>
                                <td class="divisio_impostos" colspan="3">
                                    <hr class="hr-text" data-content="${formatLang(pricelist['price_auto'], digits=6)}"/>
                                </td>
                            %else:
                                <td colspan="6">
                                    <hr class="hr-text" data-content="${formatLang(pricelist['price_auto_untaxed'], digits=6)}"/>
                                </td>
                            %endif
                        %else:
                            %if polissa['tarifa'] == "2.0TD":
                                <td colspan="3">
                                    &nbsp;
                                </td>
                                <td class="center divisio_impostos" colspan="3">
                                    &nbsp;
                                </td>
                            %else:
                                <td colspan="6">
                                    &nbsp;
                                </td>
                            %endif
                        %endif
                    %endif
                </tr>
                %endif
                <!-- FI Bloc Auto -->
            </table>
            <div class="padding_top padding_left padding_right">
            %if social_discount is not None:
                <span class="bold">* </span>${_(u"Al preu de l’energia reflectit en aquesta línia se li ha deduït el descompte social que actualment correspon a un import de %s €/kWh.") % formatLang(Decimal(social_discount), digits=max(6, len(social_discount.partition('.')[2])))}<br/>
            %endif
            %if polissa['te_assignacio_gkwh']:
                <span class="bold">(1) </span> ${_(u"Terme d'energia en cas de participar-hi, segons condicions del contracte GenerationkWh.")}<br/>
            %endif
            %if polissa['mode_facturacio_calculat'] == 'index':
                <span class="bold">(2) </span> ${_(u"Pots consultar el significat de les variables a les condicions específiques que trobaràs a continuació.")}
            %endif
            </div>
        </div>
        <!-- INICI Bloc amb impostos de 3.X i 6.X -->
        %if polissa['tarifa'] != "2.0TD":
            <h5> ${_(u"TARIFES D'ELECTRICITAT AMB IMPOSTOS")} ${pricelist['text_impostos']} ${pricelist['text_vigencia']}</h5>
            <div class="tarifes_electricitat">
                <table class="taula_custom new_taula_custom">
                    <tr style="background-color: #878787;">
                        <th></th>
                        <th>P1</th>
                        <th>P2</th>
                        <th>P3</th>
                        <th>P4</th>
                        <th>P5</th>
                        <th>P6</th>
                    </tr>
                    <tr>
                        <td class="bold">${_(u"Terme potència (€/kW i any)")}</td>
                        %for p in polissa['periodes_potencia']:
                            %if polissa['pricelist']:
                                <td class="center">
                                    <span><span>${formatLang(pricelist['power_prices'][p], digits=6)}</span></span>
                                </td>
                            %else:
                                %if prices['dict_preus_tp_potencia']:
                                    <td class="center">
                                        <span><span>${formatLang(prices['dict_preus_tp_potencia'][p], digits=6)}</span></span>
                                    </td>
                                %else:
                                    <td class="">
                                        &nbsp;
                                    </td>
                                %endif
                            %endif
                        %endfor
                    </tr>
                    %if prices['auvi']:
                        <%namespace file="/som_polissa_condicions_generals/report/components/auvi.mako" import="auvi"/>
                        ${auvi(polissa, prices, pricelist, False)}
                    %endif
                    <tr>
                        <td class="bold">${_(u"Terme energia (€/kWh)")}</td>
                        %if prices['mostra_indexada']:
                            <td class="center reset_line_height" colspan="6">
                                <span class="normal_font_weight">
                                    <b>${_(u"Tarifa indexada")}</b>${_(u"(2) - el preu horari (PH) es calcula d'acord amb la fórmula:")}
                                </span>
                                <br/>
                                <span>${_(u"PH = 1,015 * [(PHM + Pc + SA + Dsv + GdO + POsOm) (1 + Perd) + FE + F] + PTD + CA")}</span>
                                <br/>
                                <span class="normal_font_weight">${_(u"on la franja de la cooperativa")}</span>
                                <span>&nbsp;${("(F) = %s €/kWh</B>") % formatLang(pricelist.get('coeficient_k', prices['coeficient_k']), digits=6)}</span>
                            </td>
                        %else:
                            %for p in polissa['periodes_energia']:
                                %if polissa['pricelist'] and not prices['dict_preus_tp_energia']:
                                    <td class="center">
                                        <span class="">${formatLang(pricelist['energy_prices'][p], digits=6)}</span>
                                    </td>
                                %else:
                                    %if prices['dict_preus_tp_energia']:
                                        <td class="center">
                                            <span><span>${formatLang(prices['dict_preus_tp_energia'][p], digits=6)}</span></span>
                                        </td>
                                    %else:
                                        <td class="">
                                            &nbsp;
                                        </td>
                                    %endif
                                %endif
                            %endfor
                        %endif
                    </tr>
                    %if polissa['te_assignacio_gkwh']:
                    <tr>
                        <td class="bold">${_(u"(1) GenerationkWh (€/kWh)")}</td>
                        %for p in polissa['periodes_energia']:
                            %if polissa['pricelist']:
                                <td class="center">
                                    <span class="">${formatLang(pricelist['generation_prices'][p], digits=6)}</span>
                                </td>
                            %else:
                                <td class="">
                                    &nbsp;
                                </td>
                            %endif
                        %endfor
                    </tr>
                    %endif
                    %if polissa['auto'] != '00':
                    <tr>
                        <td><span class="bold">${_(u"Excedents d'autoconsum (€/kWh)")}</span></td>
                        %if polissa['mode_facturacio_calculat'] == 'index':
                            <td class="center reset_line_height" colspan="6">
                                <span class="normal_font_weight">${_(u"Tarifa indexada(2) - el preu horari de la compensació d'excedents és igual al PHM")}</span>
                            </td>
                        %else:
                            %if polissa['pricelist']:
                                <td colspan="6">
                                    <hr class="hr-text" data-content="${formatLang(pricelist['price_auto'], digits=6)}"/>
                                </td>
                            %else:
                                <td colspan="6">
                                    &nbsp;
                                </td>
                            %endif
                        %endif
                    </tr>
                    %endif
                </table>
                <div class="padding_top padding_left padding_right">
                %if polissa['te_assignacio_gkwh']:
                    <span class="bold">(1) </span> ${_(u"Terme d'energia en cas de participar-hi, segons condicions del contracte GenerationkWh.")}<br/>
                %endif
                %if polissa['mode_facturacio_calculat'] == 'index':
                    <span class="bold">(2) </span> ${_(u"Pots consultar el significat de les variables a les condicions específiques que trobaràs a continuació.")}
                %endif
                </div>
            </div>
        %endif
        <!-- FI Bloc amb impostos de 3.X i 6.X -->
    %endfor
    </div>
    <div class="styled_box padding_bottom">
        <div class="center avis_impostos">
            %if polissa['mode_facturacio_calculat'] == 'atr':
                ${_(u"Aquests preus inclouen l'Impost Especial sobre l'Electricitat (IEE) i l'IVA (IGIC a Canàries), sense perjudici de les exempcions o bonificacions que puguin ser aplicables.")}
                <br/>
                ${_(u"Els costos dels Serveis d'Ajust tenen un preu horari variable, fixat per Red Eléctrica Española (REE), no inclosos en el terme d'energia.")}
                <br/>
                ${_(u"Pots consultar altres conceptes que poden ser aplicables, com ara el lloguer de comptador, el recàrrec per potència demandada o el recàrrec per energia reactiva, a la ")}
                <a href="${url_tarifes}">${_(u"pàgina de tarifes")}</a>
                ${_(u" del nostre web, on també trobaràs més informació sobre els períodes tarifaris.")}
                <br/>
                <b>
                ${_(u"Preu Serveis Ajust amb pèrdues = SA<sub>(1)</sub> x (1 + Perd<sub>(2)</sub> / 100)")}
                </b>
                <br/>
                <b>(1)</b> ${_(u"SA: Costos dels Serveis d'Ajust per resoldre les restriccions tècniques del sistema carregats per Red Eléctrica (REE).")}
                <br/>
                <b>(2)</b> ${_(u"Perd: Coeficients de pèrdues regulades de sistema des del punt de generació al punt de consum, segons el valor publicat per REE en el moment de generar la factura.")}
            %else:
                %if polissa['mode_facturacio_calculat'] == 'index':
                    ${_(u"Els preus del terme de potència")}
                %else:
                    ${_(u"Tots els preus que apareixen en aquest contracte")}
                %endif
                ${_(u"inclouen l'Impost Especial sobre l'Electricitat (IEE) i l'IVA (IGIC a Canàries), amb el tipus impositiu vigent actualment per a cada tipus de contracte sense perjudici de les exempcions o bonificacions que puguin ser d'aplicació.")}
                <br/>
                ${_(u"Pots consultar altres conceptes que poden ser d'aplicació, tals com, el lloguer de contador, el recàrrec per potencia demandada o el recàrrec per energia reactiva, a la pàgina de tarifes de la ")}
                <a href="${url_tarifes}"><b>${_(u"nostra web")}</b></a>
                ${_(u", on també trobareu més informació sobre els períodes tarifaris.")}
            %endif
        </div>
    </div>
</%def>
