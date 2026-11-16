# Möller-Belegprüfung

Geprüft am 16.11.2026 anhand aller 12 sichtbaren Sendungspositionen aus den acht bereitgestellten Rechnungsausschnitten. Alle Beträge sind Einkaufspreise von Versandwerk. Die historischen Dieselsätze werden im Test eingesetzt. Die gespeicherten 23,5 % für neue Kalkulationen werden durch die Tests nicht verändert.

## Abgleich der Positionen

| Rechnung | Relation | Grundfracht Beleg | Diesel Beleg | Weitere Kosten | EK netto Beleg und Nachrechnung | Eingabe im Preisrechner |
| --- | --- | ---: | ---: | ---: | ---: | --- |
| 815155 | Herborn → Ostróda, Polen | 125,00 € | 22 % = 27,50 € | – | 152,50 € | Stückgut Ausland, vollständiger EK |
| 815509 | Herborn → Gerlingen, 286 km | 62,46 € | Kein gesonderter Dieselposten | – | 62,46 € | Inland, Festfracht |
| 815509 | Noordwijkerhout, Niederlande → Kiel | 127,00 € | 22 % = 27,94 € | 14,00 € Avis | 168,94 € | Stückgut Ausland, vollständiger EK |
| 814222 | Herborn → Bad Endorf, 554 km | 96,39 € | 19 % = 18,31 € | – | 114,70 € | Inland, Tariftabelle |
| 814068 | Schwerte → Siegen, 96 km | 140,00 € | 19 % = 26,60 € | – | 166,60 € | Inland, Festfracht |
| 814068 | Siegen → Iserlohn, 95 km | 140,00 € | 19 % = 26,60 € | – | 166,60 € | Inland, Festfracht |
| 813939 | Bonn → Siegen, 100 km | 140,00 € | 20 % = 28,00 € | – | 168,00 € | Inland, Festfracht |
| 813939 | Herborn → Skjern, Dänemark | 193,97 € | Kein gesonderter Dieselposten | – | 193,97 € | Stückgut Ausland, vollständiger EK |
| 813939 | Herborn → Ried im Innkreis, Österreich | 107,30 € | Kein gesonderter Dieselposten | – | 107,30 € | Stückgut Ausland, vollständiger EK |
| 823004 | Kiel → Herborn, 559 km | 290,00 € | 24,5 % = 71,05 € | 12,00 € Abholavis | 373,05 € | Inland, Festfracht |
| 823001 | Kiel, vergebliche Abholung | 35,00 € | 24,5 % = 8,58 € | – | 43,58 € | Historischer Nebenkostenbeleg, Rechentest |
| 823309 | Herborn → Bad Schmiedeberg, 438 km | 95,15 € | 23,5 % = 22,36 € | 12,00 € Avis | 129,51 € | Inland, Tariftabelle |

Alle zwölf Positionen wurden über die Berechnungsfunktionen geprüft. Elf Transportpositionen wurden zusätzlich im Streamlit-Dispositionsformular einschließlich EK→VK-Weiterrechnung getestet. Der historische Fehlabholungsbeleg wird als Rechentest aufbewahrt. Die eigenständige Auswahl „Nur vergebliche Abholung“ wurde aus dem Formular entfernt. Die Tabellenauswahl heißt „Tariftabelle (Möller 2026)“.

Für Ausland wurde der vollständige Netto-EK eingegeben und die Weiterrechnung zum Kundenpreis geprüft. Eine automatische Auslandstarifberechnung ist durch diese Prüfung nicht belegt.

Wo kein separater Dieselposten erscheint, wurde für die Nachrechnung kein zusätzlicher Dieselbetrag angesetzt. Daraus lässt sich keine allgemeine Dieselvereinbarung für diese Relationen ableiten.

## Vergleich mit der Inlandstariftabelle

| Relation | Packstück laut Beleg | Frachtpflichtiges Gewicht laut implementierter Tabelle | Grundfracht Tabelle | Grundfracht Beleg | Abweichung Beleg minus Tabelle |
| --- | --- | ---: | ---: | ---: | ---: |
| Herborn → Gerlingen | 30 kg, 75 × 56 × 25 cm, Pack | 30 kg | 47,63 € | 62,46 € | +14,83 € |
| Herborn → Bad Endorf | 92 kg, 120 × 80 × 80 cm, Europalette | 200 kg | 96,39 € | 96,39 € | 0,00 € |
| Schwerte → Siegen | 346 kg, 166 × 240 × 68 cm, EP laut Beleg | 796,8 kg | 187,81 € | 140,00 € | −47,81 € |
| Siegen → Iserlohn | 335 kg, 166 × 240 × 68 cm, EP laut Beleg | 796,8 kg | 187,81 € | 140,00 € | −47,81 € |
| Bonn → Siegen | 346 kg, 166 × 240 × 68 cm, EP laut Beleg | 796,8 kg | 187,81 € | 140,00 € | −47,81 € |
| Kiel → Herborn | 900 kg, 190 × 60 × 160 cm, EP laut Beleg | 900 kg | 255,98 € | 290,00 € | +34,02 € |
| Herborn → Bad Schmiedeberg | 140 kg, 100 × 100 × 20 cm, Einwegpalette | 200 kg | 95,15 € | 95,15 € | 0,00 € |

Die Maße wurden einschließlich der vom Standard abweichenden Europaletten übernommen. Bei den drei Autohaus-Sendungen ist das Flächengewicht von 3,984 m² × 200 kg/m² ausschlaggebend. Die Tabellenstufe beträgt bis 800 kg.

Zwei der sieben Inlandstransportfrachten stimmen direkt mit der Tabelle überein. Die fünf übrigen werden mit der im Beleg ausgewiesenen Festfracht reproduziert. Die Ursache der Unterschiede lässt sich aus den Ausschnitten allein nicht bestimmen. Insbesondere ist ein allgemein gültiger Selbstanlieferungsabschlag daraus nicht herleitbar. Der Festfracht-Test prüft die Zuschläge und Weiterrechnung auf der vorgegebenen Frachtbasis.

## Verbleibende Abweichungen beim automatisch berechneten Netto-EK

Hier werden ausschließlich Ergebnisse der Tariftabelle mit dem vollständigen Netto-EK des Belegs verglichen. Die ausgewiesenen Aviskosten werden jeweils zusätzlich angesetzt. Eine positive Differenz bedeutet einen höheren Rechnerpreis.

| Rechnung / Relation | EK Beleg | Tabelle mit Beleg-Diesel | Differenz | Tabelle mit derzeit 23,5 % Diesel | Differenz |
| --- | ---: | ---: | ---: | ---: | ---: |
| 815509 / Herborn → Gerlingen | 62,46 € | 47,63 € | −14,83 € | 58,82 € | −3,64 € |
| 814222 / Herborn → Bad Endorf | 114,70 € | 114,70 € | 0,00 € | 119,04 € | +4,34 € |
| 814068 / Schwerte → Siegen | 166,60 € | 223,49 € | +56,89 € | 231,95 € | +65,35 € |
| 814068 / Siegen → Iserlohn | 166,60 € | 223,49 € | +56,89 € | 231,95 € | +65,35 € |
| 813939 / Bonn → Siegen | 168,00 € | 225,37 € | +57,37 € | 231,95 € | +63,95 € |
| 823004 / Kiel → Herborn | 373,05 € | 330,70 € | −42,35 € | 328,14 € | −44,91 € |
| 823309 / Herborn → Bad Schmiedeberg | 129,51 € | 129,51 € | 0,00 € | 129,51 € | 0,00 € |

Für Gerlingen wurde in der Spalte mit Beleg-Diesel kein zusätzlicher Dieselbetrag angesetzt, weil der Beleg keinen getrennten Posten enthält. Eine mögliche Erklärung ist 52,49 € aus der 100-kg-Stufe × 1,19 = 62,46 €. Die 100-kg-Einstufung und ein enthaltener 19-%-Diesel sind unbestätigt.

Die drei Autohaus-Sendungen haben gleiche Maße, ähnliche Gewichte und jeweils 140 € Fracht. Eine individuelle Frachtvereinbarung ist plausibel. Der Beleg allein bestätigt deren Bedingungen nicht. Bei Kiel ist ein weiterer Abholpreisanteil denkbar. Die 34,02 € Mehrfracht sind über die vorhandene Tabelle nicht erklärt.

Die Bezeichnung „Festfracht“ auf den Rechnungen begründet allein keine Sondervereinbarung. Auch die passenden Tabellenfälle tragen diese Bezeichnung.

Der Rechner liefert den Tabellenpreis für tarifkonforme Sendungen. Die allgemeine Übereinstimmung mit Möllers Rechnungen ist wegen der fünf offenen Frachtabweichungen nicht abschließend bestätigt. Bei einer bestätigten Festfracht stimmen die fünf vollständigen EK-Beträge mit dem jeweils passenden Dieselsatz und den Nebenkosten centgenau.

## Nebenbedingungen

| Bedingung | Umsetzung und Prüfung |
| --- | --- |
| Halbpalette 75 kg, Europalette und Gitterbox 200 kg je Stück | Mindestgewicht wird mit Anzahl multipliziert und mit den übrigen Gewichten verglichen |
| 200 kg/m³ | Aus allen Packstückmaßen und Anzahlen |
| Ab 1 m² Fläche 200 kg/m² | Flächengewicht, im neuen Beleg exakt 200 kg bei 1 m² |
| Ab 2 ldm mindestens 1.000 kg, ab 3 ldm mindestens 1.200 kg | Haupttarif gemäß Nutzerentscheidung, Vergleich mit allen anderen Gewichtsbasen |
| Höheres Gewicht maßgeblich | Maximum aus Bruttogewicht, Ladungsträger-, Volumen-, Flächen- und Lademetergewicht |
| Abmessungen erforderlich, Höhe ersatzweise 175 cm | Fehlende Länge/Breite verhindern ein Ergebnis, fehlende Höhe wird mit 175 cm gerechnet |
| Länge maximal 250 cm, Höhe maximal 240 cm | Überschreitungen verhindern die Kalkulation |
| Höchstens 3,2 ldm und 8 Stellplätze je Empfänger/Relation | Überschreitungen verhindern die Kalkulation, jede Kalkulation erfasst eine Relation |
| Höchstens 2.000 kg je Packstück, bei Hebebühne 1.000 kg | Einzelgewicht wird geprüft |
| Staplerfähig oder durch eine Person abtragbar, bündig und transportsicher gepackt | Dezenter Hinweis im Formular gemäß Nutzerwunsch, ohne zusätzliche Bestätigung |
| Seitliche Be-/Entladung nach Absprache | Bei Auswahl wird Bestätigung der Absprache verlangt |
| Ab 220 cm schriftliche Anmeldung | Ab der Grenze wird Bestätigung der schriftlichen Anmeldung verlangt |

Die physischen Eigenschaften und tatsächlichen Absprachen bestätigt der Disponent. Die Anwendung kann deren Richtigkeit nicht selbst feststellen.

Die Einwegpalette wurde als eigener Ladungsträger ergänzt. Sie verwendet die Maße und das tatsächliche Gewicht mit den allgemeinen Mindestgewichten. Der neue Beleg bestätigt damit die Anwendung des Flächengewichts für eine 1 × 1 m große Einwegpalette.

## Sichtbare Rechnungssummen

| Rechnung | Netto | 19 % USt | Brutto |
| --- | ---: | ---: | ---: |
| 815155 | 152,50 € | 28,98 € | 181,48 € |
| 815509 | 231,40 € | 43,97 € | 275,37 € |
| 814222 | 114,70 € | 21,79 € | 136,49 € |
| 814068 | 333,20 € | 63,31 € | 396,51 € |
| 823004 | 373,05 € | 70,88 € | 443,93 € |
| 823001 | 43,58 € | 8,28 € | 51,86 € |

Alle sechs sichtbaren Gesamtsummen sind centgenau nachgerechnet. Rechnung 813939 zeigt Seite 1 von 2. Die sichtbaren Positionen ergeben 469,27 € netto. Die vollständige Rechnungssumme ist im Ausschnitt nicht enthalten.

Der neue Ausschnitt 823309 zeigt die Netto-Auftragssumme von 129,51 €. Umsatzsteuer und Bruttoendsumme sind dort nicht sichtbar.

## Automatisierte Prüfung

Aus dem Projektverzeichnis mit der lokalen Python-Umgebung ausführen.

```powershell
.\.venv\Scripts\python.exe -X utf8 -m unittest -v tests_moeller_invoices tests_moeller tests_moeller_ui
```

Die Belegtests prüfen zusätzlich den empfohlenen VK einschließlich bestehendem EK+-Aufschlag und Rundung. Das Kundenangebot verwendet den VK.
