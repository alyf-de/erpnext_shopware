---
title: Shopware — Bestellungen
order: 51
roles: [Sales User, Sales Manager, System Manager]
---

ERPNext holt die Bestellungen aus dem Shop. Jede Bestellung erscheint als
**Shopware-Bestellung**, so wie der Shop sie hat. Aus ihr legt ein Mitarbeiter den **Auftrag** an
oder lehnt die Bestellung ab. Ist die Statusübertragung eingeschaltet, folgt die Bestellung im
Shop dem Auftrag; siehe [Status im Shop](#status-im-shop).

Die Einrichtung steht in [Einrichtung](shopware-einrichtung.md).

## Welche Bestellungen ankommen

Etwa alle 15 Minuten (Voreinstellung) liest ERPNext die offenen Bestellungen des Shops.

| Bestellung im Shop | In ERPNext |
| --- | --- |
| ohne Zahlung im Shop, etwa auf Rechnung oder Vorkasse | erscheint beim nächsten Lauf |
| im Shop bezahlt, etwa über PayPal oder Kreditkarte | erscheint beim nächsten Lauf |
| Zahlung im Shop nicht abgeschlossen | erscheint nicht. Sobald die Zahlung eingeht, kommt sie nach. |
| vor dem eingestellten Startzeitpunkt aufgegeben | erscheint nie |
| schon storniert oder in Bearbeitung, bevor ERPNext sie gelesen hat | erscheint nicht |

Der Shop legt eine Bestellung an, bevor er den Kunden zum Zahlungsanbieter schickt.
Bricht der Kunde dort ab, bleibt im Shop eine offene Bestellung ohne Zahlung zurück. Diese
Bestellungen lässt ERPNext aus.

## Von der Bestellung zum Auftrag

Im Formular steht links, was der Shop gesendet hat, und rechts, was in den Auftrag geht.

1. **Bestellung öffnen.** Neue Bestellungen haben den Status „Neu“. Der *Vergleich* zeigt in der
   Spalte *Shopware* sofort, wer was bestellt hat.
2. **Kunde zuordnen** im Abschnitt *In ERPNext zuordnen*:
   - Hat dasselbe Kundenkonto des Shops schon einmal bestellt, ist der Kunde von damals
     eingetragen. Bei Gastbestellungen nie.
   - Sonst zeigt das Formular unter *Kunden mit dieser E-Mail-Adresse* passende Kunden. Ein Klick
     trägt den Kunden ein und speichert.
   - Oder den Kunden von Hand wählen und speichern.
   - Gibt es den Kunden noch nicht: **Kunde anlegen**, siehe unten.
3. **Adressen prüfen.** *Rechnungsadresse* und *Lieferadresse* sind eingetragen, wenn der Kunde
   schon eine Adresse mit gleicher Anschrift hat. Bleibt ein Feld leer,
   legt ERPNext die Adresse aus der Bestellung zusammen mit dem Auftrag neu an. Eine andere
   Adresse des Kunden lässt sich wählen.
4. **Den *Vergleich* durchgehen.** Die Spalte *Auftrag* zeigt jetzt, wie der Auftrag entstehen
   würde.
5. **Auftrag anlegen.**

Der Auftrag entsteht als Entwurf. Dort das Lieferdatum anpassen, prüfen und buchen. Weicht der
Auftrag beim Buchen von der Shopware-Bestellung ab, listet ERPNext die Abweichungen auf und fragt
nach.

Sobald ein Auftrag existiert, lässt sich an der Bestellung nichts mehr ändern. Über dem Vergleich
steht dann der Auftrag mit seinem Status.

<!-- screenshot: images/shopware-bestellungen-1.png — Shopware-Bestellung im Status „Neu“ mit zugeordnetem Kunden: Kopf, Abschnitt „In ERPNext zuordnen“, Vergleich, Knöpfe „Auftrag anlegen“ und „Ablehnen“ -->

### Kunde anlegen

**Kunde anlegen** öffnet einen Dialog:

- *Kundenname*, *Kundentyp* und *Kundengruppe* sind vorbelegt und lassen sich ändern.
- *USt-IdNr.* ist die Nummer aus dem Shop. Der Shop prüft sie nicht: bitte prüfen und wenn nötig
  korrigieren oder leeren.
- *Steuerkategorie* ist optional, für Systeme, die mit Steuerkategorien arbeiten. Sie wird nie
  aus dem Shop übernommen.

ERPNext legt den Kunden mit einem Kontakt für den Besteller an und trägt ihn in die Bestellung ein.

### Artikel zuordnen

Jede Produktzeile ist schon einem Artikel zugeordnet: dem mit der *Shopware-Produkt-ID* des
Produkts, sonst dem Shop-Artikel mit seiner Produktnummer als *Shop-Produktnummer*. Deaktivierte
Artikel werden nicht zugeordnet. Fehlt ein
Artikel, nennt das Formular die Zeile, und der Abschnitt *Artikel zuordnen* unter dem Vergleich
ist aufgeklappt: dort in der Spalte *Artikel* wählen.

## Der Vergleich

Der Vergleich stellt die Daten des Shops und die des Auftrags nebeneinander: Kunde,
Rechnungsadresse, Lieferadresse, Positionen, Versand, Rabatt, Steuer, Gesamtbetrag und
Zahlungsbedingungen. Zeilen, die abweichen, sind rot hinterlegt, und über der Tabelle steht, wie
viele es sind und welche.

- **Ohne Kunde** ist die Spalte *Auftrag* leer.
- **Vor dem Anlegen** zeigt sie den Auftrag, wie er entstehen würde.
- **Danach** zeigt sie den Auftrag, wie er jetzt ist. Wird am Auftrag eine Menge, ein Preis oder
  der Kunde geändert, ist das hier als Abweichung zu sehen.

Über der Tabelle steht auch, ob die Beträge brutto oder netto sind. Das richtet sich nach dem
Auftrag. Die Zeile *Steuervorlage* nennt zur Information den Steuerstatus des Shops und die
Vorlage, die ERPNext gewählt hat. Die Zeile *Bezahlung* gibt es nur bei Bestellungen, deren
Zahlung ERPNext bucht; siehe [Zahlung aus dem Shop](#zahlung-aus-dem-shop).

Eine Position steht im Auftrag in der Einheit, in der der Artikel seinen Preis hat, etwa
eine Packung. Das ist die Einheit, in der der Shop verkauft.

### Steuern

Maßgeblich ist, wie ERPNext für diesen Kunden Steuern berechnet: Steuervorlage und Steuern des
Auftrags entstehen nach den Regeln von ERPNext, wie bei einem Auftrag, der von Hand erfasst wird.
Was der Shop berechnet hat, netto, brutto oder steuerfrei, wird nur verglichen.

Weichen *Steuer* oder *Gesamtbetrag* vom Shop ab, fragt **Auftrag anlegen** nach und zeigt beide
Werte und die Steuervorlage. Nach der Bestätigung entsteht der Auftrag mit den Werten von ERPNext,
und ein Kommentar an der Bestellung hält die Abweichung fest. Stimmt die Steuer von ERPNext nicht,
erst die Daten des Kunden in ERPNext korrigieren und die Bestellung neu laden.

Zwei kleine Abweichungen sind normal und nur zu bestätigen:

- Berechnet der Shop brutto und ERPNext für diesen Kunden keine Steuer, kann die Nettosumme um
  einen Cent abweichen.
- Bei einer Brutto-Bestellung mit Rabatt aus einer Aktion des Shops kann die Steuer um einen Cent
  abweichen. Der Gesamtbetrag stimmt.

## Was der Auftrag bekommt

- den Kunden und die Adressen aus der Zuordnung,
- je Produktzeile eine Position zum Preis des Shops, in der Einheit des Artikelpreises,
- den Versand als eigene Position mit dem Versandartikel aus den Einstellungen, außer er ist
  kostenlos,
- Rabatte aus Aktionen des Shops als zusätzlichen Rabatt,
- *Preisregel ignorieren*, damit ERPNext nicht ein zweites Mal rabattiert. Das gilt auch für
  Lieferschein und Rechnung zu diesem Auftrag.
- die Zahlungsbedingungen, die in den Einstellungen zur Zahlungsmethode hinterlegt sind. Ist
  nichts hinterlegt, gelten die Bedingungen des Kunden.
- Bestellnummer und Bestelldatum des Shops als Bestellung des Kunden,
- die Sprache der Bestellung als Drucksprache,
- als Lieferdatum den Tag des Anlegens.

Auftrag, Lieferschein und Rechnung zeigen die Shopware-Bestellung, zu der sie gehören.

## Zahlung aus dem Shop

Hat der Kunde im Shop bezahlt, etwa über PayPal oder Karte, liegt das Geld beim Zahlungsanbieter, bevor es eine
Rechnung gibt. ERPNext bucht dafür eine **Zahlung**, sobald der Auftrag gebucht wird:

- vom Kunden auf das Konto der Zahlungsweise,
- über den Betrag, den der Shop eingezogen hat,
- mit dem Tag der Zahlung als Buchungsdatum,
- mit der Referenz des Zahlungsanbieters als Referenznummer, sonst der Bestellnummer,
- dem Auftrag als Anzahlung zugeordnet.

Das gilt nur für Zahlungsmethoden, bei denen der Systemverwalter eine *Zahlungsweise* hinterlegt
hat; siehe [Zahlungen aus dem Shop buchen](shopware-einrichtung.md#zahlungen-aus-dem-shop-buchen).

- **Im Vergleich** steht dazu die Zeile *Bezahlung*: links Betrag und Zahlungsstatus des Shops,
  rechts vor dem Buchen des Auftrags „Wird beim Buchen des Auftrags erfasst.“, danach Name und
  Betrag der Zahlung. Die Zahlung steht auch an der Bestellung unter *Verknüpfungen*.
- **Die Rechnung** zum Auftrag übernimmt die Anzahlung von selbst, direkt aus dem Auftrag oder
  über den Lieferschein: *Zuweisungen automatisch zuordnen (FIFO)* ist angehakt, und schon der
  Entwurf zeigt, was noch aussteht. Bei Teilrechnungen nimmt jede ihren Teil. Wer die Anzahlung
  in einer Rechnung nicht verrechnen will, entfernt dort den Haken und löscht die Zeile unter
  *Anzahlungen*. Ohne das Entfernen des Hakens kommt die Zeile beim Speichern zurück.
- **Weicht der Betrag ab,** bucht ERPNext, was der Shop eingezogen hat. Ist das mehr als der
  Auftrag, bleibt der Rest als Guthaben des Kunden stehen. Ist es weniger, bleibt der Rest auf
  der Rechnung offen. Das gilt auch für die Cent-Abweichungen aus [Steuern](#steuern).
- **Kann die Zahlung nicht gebucht werden,** etwa weil die Konten für diesen Tag schon
  eingefroren sind, lässt sich der Auftrag nicht buchen. Die Meldung nennt den Grund.

Geht das Geld erst später ein, bucht der nächste Lauf die Zahlung. Das ist der Fall, wenn die
Zahlung beim Buchen des Auftrags erst reserviert war (Zahlungsstatus „Autorisiert“) oder wenn
ein Kunde eine Bestellung auf Rechnung nachträglich über PayPal bezahlt. Bis dahin steht im
Vergleich „Wird erfasst, sobald der Shop die Zahlung als bezahlt meldet.“

- **Ist der Auftrag dann schon abgerechnet,** ganz oder zum Teil, bleibt die Zahlung ohne
  Zuordnung. Die nächste Rechnung des Auftrags nimmt sie von selbst. Einer schon gebuchten
  Rechnung ordnet die Buchhaltung sie über den **Zahlungsabgleich** zu.
- **Ein Rechnungsentwurf, den es dann schon gibt,** übernimmt die Anzahlung nicht von selbst:
  dort **Erhaltene Anzahlungen aufrufen** anklicken.

Was ERPNext nicht tut:

- **Stornierter Auftrag:** Die Zahlung bleibt gebucht, als Guthaben des Kunden ohne Zuordnung.
  Der berichtigte Auftrag bekommt keine zweite; seine Rechnung nimmt das Guthaben auf.
- **Stornierte Zahlung:** Sie wird nicht neu angelegt. Im Vergleich steht dann ihr Name mit
  „storniert“, rot hinterlegt. Wird sie berichtigt, steht dort bis zum Buchen der neuen Zahlung
  deren Name mit „Entwurf“.
- **Gebühren, Erstattungen und Rückbuchungen** des Zahlungsanbieters bucht die Buchhaltung.
- **Zahlungsmethoden ohne Zahlungsanbieter,** etwa Rechnung und Vorkasse: keine Zahlung, auch wenn die Bestellung im Shop als bezahlt markiert
  ist. Dieses Geld kommt auf dem Bankkonto an.
- **Zahlung nach dem Abschluss:** Ist die Bestellung in ERPNext und im Shop abgeschlossen, liest
  ERPNext sie nicht mehr nach. Eine Zahlung, die erst danach eingeht, bucht die Buchhaltung.

Steht im Vergleich „Nicht erfasst.“, hat eine bezahlte Bestellung einen gebuchten Auftrag, aber
keine Zahlung, etwa weil die Zahlungsweise erst später hinterlegt wurde. Die Buchhaltung bucht
die Zahlung dann von Hand.

Nennt die Zeile dazu eine Währung, wird das Forderungskonto des Kunden oder das Konto der
Zahlungsweise in einer anderen Währung geführt als die Bestellung. ERPNext legt dann keine Zahlung
an, weil der Betrag ohne Umrechnung gebucht würde. Auch diese Zahlung bucht die Buchhaltung von
Hand.

## Status

| Status | Bedeutung |
| --- | --- |
| Neu | Die Bestellung ist angekommen, es gibt keinen Auftrag. |
| Auftrag erstellt | Der Auftrag existiert als Entwurf. |
| Bestätigt | Der Auftrag ist gebucht. |
| Abgeschlossen | Der Auftrag ist vollständig geliefert oder geschlossen. |
| Abgelehnt | Die Bestellung wurde abgelehnt. |
| Im Shop storniert | Die Bestellung wurde im Shop storniert, bevor ein Auftrag entstand. |

Der Status folgt dem Auftrag von selbst.

## Status im Shop

Ist in den Shopware-Einstellungen *Bestellstatus automatisch übertragen* angehakt, schreibt
ERPNext den Stand der Bestellung in den Shop. Der Kunde sieht ihn in seinem Konto, und der Shop
schickt ihm seine Status-E-Mails. Das geschieht beim nächsten Import der Bestellungen, in der
Voreinstellung nach spätestens 15 Minuten.

| In ERPNext | Bestellung im Shop | Lieferung im Shop |
| --- | --- | --- |
| Auftrag gebucht | In Bearbeitung | unverändert |
| Ein Teil geliefert | unverändert | Teilweise versandt |
| Alles geliefert | Abgeschlossen | Versandt |
| Auftrag geschlossen | Abgeschlossen | „Teilweise versandt“, wenn ein Teil geliefert wurde, sonst unverändert |
| Bestellung abgelehnt | Storniert | Storniert, falls noch offen |

- **Einen Auftrag zu stornieren, schreibt nichts.** Stornieren ist in ERPNext der Weg, einen
  gebuchten Auftrag zu korrigieren; die Bestellung im Shop bleibt „In Bearbeitung“. Im Shop
  storniert wird nur durch [Ablehnen](#ablehnen).
- **ERPNext geht nur vorwärts.** Retouren, das Wiederöffnen und Teilstornos werden im Shop von
  Hand gepflegt.
- **Ist die Bestellung im Shop schon abgeschlossen oder storniert,** schreibt ERPNext nichts
  mehr, auch nicht an der Lieferung.
- **Der Zahlungsstatus wird nicht geschrieben.** Eine Erstattung geht von Hand über den
  Zahlungsanbieter.
- **Welche E-Mails der Kunde bekommt,** legen die Flows im Shop fest, nicht ERPNext.

Lehnt der Shop einen Schritt ab, steht der Grund im Feld *Fehler bei der Statusübertragung* im
Kopf der Bestellung. ERPNext versucht es bei jedem Lauf erneut; das Feld leert sich, sobald es
gelingt. Der Systemverwalter sieht jede Statusänderung, die ERPNext für die Bestellung gesendet
hat, über **Shop-Protokoll** an der Bestellung.

## Korrigieren

- **Kleinigkeit am Entwurf:** direkt am Auftrag ändern. Der Vergleich zeigt die Abweichung zum
  Shop. Ein am Auftrag geänderter Kunde wird in die Bestellung übernommen.
- **Falsch zugeordnet:** den Entwurf löschen. Die Bestellung ist wieder „Neu“, die Zuordnung lässt
  sich ändern, der Auftrag neu anlegen.
- **Schon gebucht:** den Auftrag stornieren. Danach entweder den Auftrag berichtigen oder aus der
  Bestellung einen neuen anlegen. Zu einer Bestellung gibt es immer nur einen Auftrag, der nicht
  storniert ist. Eine [Zahlung aus dem Shop](#zahlung-aus-dem-shop) bleibt dabei gebucht.

Ein Kunde oder eine Adresse, die für die falsche Zuordnung angelegt wurde, bleibt bestehen und
wird bei Bedarf von Hand gelöscht. Frühere, stornierte Aufträge stehen an der Bestellung unter
*Verknüpfungen*.

Wird ein Auftrag aus dem Shop dupliziert, ist die Kopie ein gewöhnlicher Auftrag ohne Bezug zur
Bestellung.

## Ablehnen

**Ablehnen** fragt nach einem Grund und setzt die Bestellung auf „Abgelehnt“. Der Grund steht
danach im Kopf der Bestellung. Eine abgelehnte Bestellung lässt sich nicht wieder öffnen. Ablehnen
geht, solange die Bestellung „Neu“ oder „Im Shop storniert“ ist, also nicht, während ein Auftrag
existiert.

Ist die [Statusübertragung](#status-im-shop) eingeschaltet, storniert ERPNext die Bestellung
beim nächsten Lauf auch im Shop, und der Shop benachrichtigt den Kunden. Den Grund der Ablehnung
erfährt der Kunde dadurch nicht. Eine Zahlung wird nicht erstattet: Hat der Kunde schon bezahlt,
die Erstattung von Hand über den Zahlungsanbieter veranlassen.

Soll eine Bestellung storniert werden, deren Auftrag schon gebucht ist: den Auftrag stornieren,
dann die Bestellung ablehnen.

Ohne Statusübertragung ändert das Ablehnen im Shop nichts; die Bestellung bleibt dort offen.
Sie wird dann im Shop von Hand storniert, damit der Kunde den richtigen Stand sieht. Welcher der
beiden Fälle gilt, sagt der Dialog beim Ablehnen.

Die Menge der Bestellung gibt die nächste Bestandsübertragung wieder frei. Der Shop bucht sie
beim Stornieren auch selbst zurück; ERPNext überträgt den Bestand ihrer Artikel deshalb nach
jeder Stornierung erneut, sodass die Zahl im Shop stimmt.

Wird eine abgelehnte Bestellung im Shop wieder geöffnet, bleibt sie in ERPNext abgelehnt, und
ERPNext storniert sie nicht noch einmal. Der Shop zieht ihre Menge dabei wieder ab; danach in
den Shopware-Einstellungen **Bestand jetzt übertragen** drücken.

## Wann kein Auftrag angelegt werden kann

Das Formular nennt den Grund über dem Vergleich.

| Grund | Was zu tun ist |
| --- | --- |
| Es ist kein Kunde gesetzt. | Kunde zuordnen und speichern. |
| Zeile … in „Artikel zuordnen“: Es ist kein Artikel gesetzt. | Den Artikel in der Zeile wählen. Gibt es ihn nicht, zuerst anlegen. |
| Zeile … in „Artikel zuordnen“: Artikel … braucht genau einen heute gültigen Preis in Preisliste … | Der Artikel hat dort keinen gültigen Preis oder Preise in mehreren Einheiten. Den Artikelpreis pflegen, sodass genau einer gilt: Seine Einheit ist die Einheit, in der der Shop verkauft. |
| Die Bestellung ist im Shop storniert. | Kein Auftrag nötig. |
| Die Zahlungsmethode … fehlt in den Shopware-Einstellungen. | Der Systemverwalter trägt sie ein. |
| Die Zahlung ist …, nicht bezahlt oder autorisiert. | Abwarten: Die Zahlung beim Zahlungsanbieter ist noch nicht eingegangen. |
| Die Bestellung hat Versandkosten, aber … fehlt der Versandartikel. | Der Systemverwalter trägt den Versandartikel ein. |
| Der Status ist … | Es gibt schon einen Auftrag, oder die Bestellung ist abgelehnt. |

## Was sich nachträglich ändert

Solange eine Bestellung nicht abgeschlossen ist, liest ERPNext bei jedem Lauf nach, ob sich im
Shop etwas getan hat: *Bestellstatus*, *Lieferstatus*, *Zahlungsmethode*, *Zahlungsstatus*,
*Zahlungsreferenz*, *Zahlungsbetrag* und *Bezahlt am*. Alles andere bleibt so, wie es beim
Import war.

In drei Fällen hinterlässt ERPNext einen Kommentar an der Bestellung:

- Der Kunde hat die Zahlungsmethode gewechselt. Der Kommentar nennt die alte und die neue.
- Die Bestellung wurde im Shop storniert.
- Eine stornierte Bestellung wurde im Shop wieder geöffnet. Sie ist dann wieder „Neu“.

Gibt es schon einen Auftrag, bleibt der Status der Bestellung, wie er ist. Der Auftrag bekommt
denselben Kommentar, und die Bestellung zeigt oben einen Hinweis. ERPNext storniert nichts von
selbst: Was mit dem Auftrag geschieht, entscheidet der Mitarbeiter.

## Reiter Shop-Daten

Der Reiter enthält die Bestellung so, wie der Shop sie gesendet hat: Kunde, Adressen und Summen,
darunter die technischen Angaben und die Bestellung im Rohformat. Bei einer Brutto-Bestellung sind
*Einzelpreis* und *Summe* einer Zeile Bruttobeträge, sonst Nettobeträge.

## Übertragungsfehler

Stimmt beim Import etwas nicht, steht es im Feld *Übertragungsfehler* im Kopf der Bestellung.

| Meldung | Was zu tun ist |
| --- | --- |
| Die Zahlungsmethode … fehlt in den Shopware-Einstellungen. | Der Shop hat eine Zahlungsmethode, die ERPNext noch nicht kennt. Der Systemverwalter trägt sie in den Shopware-Einstellungen ein. Die Meldung verschwindet beim nächsten Lauf. |
| Die Bestellung existiert im Shop nicht mehr. | Die Bestellung wurde im Shop gelöscht. Im Shop klären, was passiert ist. |

Fehlt eine Bestellung ganz, die im Shop offen ist: Der Systemverwalter findet den Grund im
Fehlerprotokoll und die Bestellung, wie der Shop sie geliefert hat, im
[Protokoll](shopware-einrichtung.md#protokoll). ERPNext versucht es bei jedem Lauf erneut.
