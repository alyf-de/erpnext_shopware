---
title: Shopware — Einrichtung
order: 52
roles: [System Manager]
---

Die Verbindung zum Shop wird einmal in den **Shopware-Einstellungen** eingerichtet. Nur
Systemverwalter sehen sie. Von selbst passiert danach nichts: Jeder Schritt ist ein Knopf, und in
den Shop geschrieben wird erst, wenn *Produkte automatisch übertragen* oder *Bestand automatisch
übertragen* angehakt ist oder **Bestand jetzt übertragen** gedrückt wird.

Was im laufenden Betrieb übertragen wird, steht in [Artikel übertragen](shopware.md).

## Die Reihenfolge

1. **Verbindung eintragen**: *Shop-URL*, *Verkaufskanal-ID*, *Zugriffsschlüssel-ID* und
   *Geheimschlüssel* ausfüllen, *Aktiviert* anhaken, speichern. Woher die Werte kommen, steht
   unten. Die *Preisliste* ist die, deren Preise der Shop bekommt und mit der die Aufträge aus
   Shop-Bestellungen angelegt werden. In *Unterstützte Sprachen* (Reiter *Produkte*) steht jede
   Sprache des Shops mit ihrem Sprachcode dort, zum Beispiel Deutsch mit „de-DE“, Englisch mit
   „en-GB“ und Französisch mit „fr-FR“. *Standard* bekommt die Sprache, in der die Texte in
   ERPNext stehen; in die anderen wird übersetzt. Wird eine Sprache später
   entfernt, bleiben ihre Übersetzungen im Shop stehen und werden nicht mehr geändert. Die
   Tabelle *Steuern* (Reiter *Produkte*) ausfüllen, siehe [Steuersätze im Shop](#steuersatze-im-shop).
2. **Verbindung prüfen.** Die Meldung nennt die Shopware-Version und den Namen des
   Verkaufskanals. Stimmt der Name nicht, ist die *Verkaufskanal-ID* falsch.
3. **Festlegen, was ERPNext pflegt**: im Reiter *Produkte* unter *ERPNext pflegt* die Teile eines
   Produkts anhaken, die aus ERPNext kommen sollen, und speichern. Was nicht angehakt ist, bleibt
   im Shop, wie es ist. Siehe [Was ERPNext pflegt](#was-erpnext-pflegt).
4. **Vorhandene Produkte verknüpfen.** ERPNext sucht zu jedem Shop-Artikel das Produkt im Shop
   und merkt es sich am Artikel. Dabei wandelt es die Produkte mit Varianten in Vorlage und
   Varianten um und übernimmt von den angehakten Teilen die Eigenschaften, die
   Cross-Selling-Listen und die Bilder aus dem Shop.
   Im Shop ändert das nichts. Der Lauf muss vor der ersten Lagerbuchung der Varianten laufen.
5. **Produkte mit Shop vergleichen.** ERPNext schreibt eine Datei mit jeder Abweichung zwischen
   Artikel und Shop, mit angehaktem *Kategoriebaum* eine zweite für die Kategorien. Im Shop ändert
   das nichts. Die Datei durchgehen, Daten in ERPNext
   korrigieren, erneut vergleichen, bis nur noch steht, was gewollt ist. Siehe
   [Vergleich mit dem Shop](shopware-vergleich.md).
6. **Einzelne Artikel übertragen**: an zwei oder drei Artikeln **Jetzt an Shop übertragen**
   anklicken und das Ergebnis im Shop ansehen.
7. **Eine andere Schnittstelle, die in den Shop schreibt, abschalten.** Laufen beide,
   überschreiben sie sich gegenseitig Preise und Texte.
8. ***Produkte automatisch übertragen* anhaken** (Reiter *Produkte*), speichern. Der nächste Lauf überträgt einmal
   alle Shop-Artikel. Danach gehen nur noch Änderungen an den Shop.

<!-- screenshot: images/shopware-einrichtung-1.png — Shopware-Einstellungen, ausgefüllt und aktiviert, mit den Knöpfen „Verbindung prüfen“, „Vorhandene Produkte verknüpfen“ und „Produkte mit Shop vergleichen“ -->

Die Knöpfe erscheinen erst, wenn *Aktiviert* angehakt und gespeichert ist.

## Was ERPNext pflegt

Immer übertragen werden, sobald *Produkte automatisch übertragen* angehakt ist oder an einem
Artikel **Jetzt an Shop übertragen** gedrückt wird: Produktnummer, Name, Preis, Steuer, ob der
Artikel aktiv ist, Lieferzeit,
Wiederauffüllzeit, Abverkauf, maximale Bestellmenge, die Sichtbarkeit im
Verkaufskanal und die Varianten mit ihren Optionen. Für fünf weitere Teile eines Produkts und für
den Kategoriebaum legt der Abschnitt *ERPNext pflegt* fest, ob sie aus ERPNext kommen:

| Haken | Teil des Produkts |
| --- | --- |
| *Bilder* | die *Shop-Bilder* des Artikels mit Alt-Text und Titel |
| *Cross-Selling* | die Listen aus dem *Shop-Cross-Selling*. Dynamische Listen des Shops bleiben immer. |
| *Kategorien* | die Zuordnung zu den *Shop-Kategorien* |
| *Kategoriebaum* | die **Shop-Kategorien** selbst: Namen, Texte, übergeordnete Kategorie, Reihenfolge, Aktiv und Sichtbarkeit in der Navigation, siehe [Shop-Kategorien](shopware.md#shop-kategorien). Unabhängig von *Kategorien*. |
| *Eigenschaften* | die *Shop-Eigenschaften*. Die Optionen einer Variante und die **Artikelattribute** mit ihren Werten werden immer übertragen. |
| *Beschreibung und SEO-Texte* | Beschreibung, Meta-Titel und Meta-Beschreibung in allen Sprachen. Der Name wird immer übertragen. |

Ein angehakter Teil steht nach der Übertragung im Shop so wie am Artikel; was das Produkt darüber
hinaus hat, wird entfernt. Beim *Kategoriebaum* entfernt ERPNext nichts: Eine Kategorie, die nur
der Shop hat, behält alles außer ihrem Platz unter ihren Geschwistern. Ein Teil ohne Haken gehört
dem Shop:

- Die Übertragung sendet ihn nicht und löscht nichts davon.
- Der Vergleich zeigt ihn nicht, und das Verknüpfen übernimmt ihn nicht.
- Ein Fehler in diesem Teil, etwa ein Bild, das der Shop nicht annimmt, hält den Artikel nicht
  zurück.
- Am Artikel bleiben die Felder sichtbar. Was dort steht, wird nicht übertragen.

**Einen Haken später setzen:** Die nächste Übertragung sendet jeden Shop-Artikel erneut, auch
einen ohne Daten in diesem Teil: Ein Artikel ohne *Shop-Bilder* verliert dann seine Bilder im
Shop. Deshalb in dieser Reihenfolge vorgehen:

1. *Produkte automatisch übertragen* abhaken und speichern.
2. Den Teil anhaken und speichern.
3. **Vorhandene Produkte verknüpfen**, damit ERPNext den Teil aus dem Shop übernimmt. Kategorien,
   Meta-Texte und die Beschreibung in der Standardsprache übernimmt der Lauf bei den Artikeln
   nicht; sie müssen in ERPNext stehen. Beim *Kategoriebaum* übernimmt er die Texte der
   Shop-Kategorien, siehe [Produkte verknüpfen](#produkte-verknupfen).
4. **Produkte mit Shop vergleichen** und die Abweichungen klären. Beim *Kategoriebaum* stehen sie
   in einer zweiten Datei, siehe [Vergleich mit dem Shop](shopware-vergleich.md#kategorien).
5. *Produkte automatisch übertragen* wieder anhaken.

**Einen Haken entfernen:** Die nächste Übertragung sendet jeden Shop-Artikel einmal ohne den Teil.
Im Shop bleibt er, wie er ist. Beim *Kategoriebaum* wird kein Artikel erneut gesendet: ERPNext
fasst die Kategorien des Shops nur nicht mehr an.

## Steuersätze im Shop

Welchen Steuersatz ein Produkt im Shop bekommt, legt die Tabelle *Steuern* im Reiter *Produkte*
der **Shopware-Einstellungen** fest: je Zeile eine *Artikelsteuervorlage* und der
*Steuersatz im Shop (%)*. Eine Zeile ohne Vorlage gilt für alle übrigen Artikel. Jede Vorlage
darf nur einmal in der Tabelle stehen, eine Zeile ohne Vorlage höchstens einmal.

ERPNext sucht die Vorlage in der Artikelsteuer des Artikels, dann seiner Artikelgruppe und der
Gruppen darüber, die nächste zuerst. Auf jeder Stufe zählen nur Vorlagen, die in der Tabelle
stehen und deren *Gültig ab* leer ist oder nicht in der Zukunft liegt; von ihnen gilt die mit dem
spätesten *Gültig ab*. Findet ERPNext auf keiner Stufe eine, gilt die Zeile ohne Vorlage. Fehlt
auch sie, wird der Artikel nicht übertragen, und die Meldung am Artikel nennt die Tabelle.

Den Satz muss es im Shop als Steuersatz geben. Sonst meldet der Artikel „Der Shop hat keinen
Steuersatz von … %“.

## Vor Schritt 8 klären

Die Punkte zu Texten, Eigenschaften, Cross-Selling und Bildern gelten nur für Teile, die unter
*ERPNext pflegt* angehakt sind.

- **Leere Texte in ERPNext leeren den Shop.** Hat ein Artikel in ERPNext keinen Meta-Titel, der
  Shop aber einen, ist er nach der ersten Übertragung auch im Shop leer. Die Vergleichsdatei zeigt
  diese Fälle: Zeilen mit leerem *Wert in ERPNext*.
- **Preise je Kundengruppe und Sichtbarkeit in anderen Verkaufskanälen** werden bei der ersten
  Übertragung entfernt.
- **Eigenschaften** überträgt ERPNext und entfernt am Produkt, was am Artikel nicht steht. Sie
  müssen deshalb vorher mit Schritt 4 aus dem Shop übernommen sein. Zeilen „Shop-Eigenschaften
  unvollständig“ in der Ergebnisdatei vorher klären.
- **Cross-Selling** überträgt ERPNext und löscht am Produkt jede manuelle Liste, die nicht aus
  ERPNext kommt. Die Listen müssen deshalb vorher mit Schritt 4 übernommen sein. Zeilen
  „Shop-Cross-Selling unvollständig“ in der Ergebnisdatei vorher klären.
- **Kategoriebaum:** Jede Shop-Kategorie, die es im Shop schon gibt, braucht vorher ihre
  *Shopware-Kategorie-ID*, eingetragen von Hand oder über den Datenimport. Eine Kategorie ohne ID legt
  die erste Übertragung im Shop neu an, auch wenn es dort schon eine mit demselben Namen gibt.
  Die Kategorien, die der Vergleich als „Neue Kategorie“ nennt, vorher prüfen. Auch die oberste
  Kategorie des Shops, unter der die Navigation hängt, braucht eine Shop-Kategorie mit ihrer ID:
  Eine Shop-Kategorie ohne *Übergeordnete Kategorie* wird im Shop zu einer obersten Kategorie. Der
  Vergleich zeigt das als Abweichungen in `parentId`.
- **Bilder** überträgt ERPNext und löscht am Produkt jedes Bild, das nicht in den *Shop-Bildern*
  des Artikels steht. Die Bilder müssen deshalb vorher mit Schritt 4 übernommen sein; das Löschen
  lässt sich nicht rückgängig machen. Zeilen „Shop-Bilder nicht importiert“ in der Ergebnisdatei
  vorher klären.

## Woher die Zugangsdaten kommen

In der Shopware-Administration unter *Einstellungen → System → Integrationen* eine Integration
anlegen. Sie muss Produkte, Eigenschaften, Cross-Selling und Medien lesen und schreiben, Medien
anlegen und löschen und Bestellungen lesen dürfen. Ohne die Rechte an den Medien lehnt der Shop das
Hochladen der Bilder ab.

| Feld | Wert |
| --- | --- |
| *Shop-URL* | Adresse des Shops, etwa `https://www.example.com`, ohne `/admin` |
| *Zugriffsschlüssel-ID* | „Zugangs-ID“ der Integration |
| *Geheimschlüssel* | „Sicherheitsschlüssel“ der Integration. Shopware zeigt ihn nur einmal, beim Anlegen. |
| *Verkaufskanal-ID* | die Kennung des Verkaufskanals: in der Administration den Verkaufskanal öffnen, sie steht in der Adresszeile hinter `/detail/` |

## Produkte verknüpfen

**Vorhandene Produkte verknüpfen** läuft im Hintergrund. Am Ende kommt eine Meldung mit den
Zahlen, und die Ergebnisdatei hängt an den Shopware-Einstellungen.

Zugeordnet wird über die Nummer: Ein Artikel gehört zum Produkt mit seiner *Shop-Produktnummer*.
Dabei
übernimmt ERPNext Namen und Beschreibungen in den anderen *Unterstützten Sprachen* aus dem Shop
als **Shopware-Übersetzung**, **nur wo ERPNext noch keine hat**. Ein Text, der dem in der
Standardsprache gleicht, wird nicht übernommen.

Beschreibungen, die *Shop-Eigenschaften* der Artikel, Cross-Selling-Listen, Bilder und die Texte
der Kategorien übernimmt der Lauf nur, wenn der Teil unter [*ERPNext pflegt*](#was-erpnext-pflegt)
angehakt ist. Namen, Artikelattribute und Varianten übernimmt er immer.

Außerdem übernimmt der Lauf die Eigenschaften des Shops:

- Jede Eigenschaftsgruppe wird ein **Artikelattribut**, jede ihrer Optionen ein Wert darin. Ein
  Artikelattribut mit demselben Namen in der Standardsprache wird verwendet statt neu angelegt.
- Namen in den *Unterstützten Sprachen* werden als **Shopware-Übersetzung** gespeichert, wenn sie
  vom Namen in der Standardsprache abweichen.
- Die Eigenschaften jedes Produkts kommen in die *Shop-Eigenschaften* seines Artikels, wenn die
  Tabelle dort leer ist.

Auch die Lieferzeiten des Shops übernimmt der Lauf: Fehlt eine als **Shopware-Lieferzeit**, legt
er sie mit Name und ID an; einer vorhandenen ohne *Shopware-ID* trägt er die ID ein. Das Ergebnis
nennt, was angelegt wurde. In den Shop schreibt er dabei nichts, und ERPNext legt dort nie eine
Lieferzeit an: Eine neue Lieferzeit wird im Shop angelegt und mit dem nächsten Lauf übernommen.

Zuletzt wandelt der Lauf die Produkte mit Varianten um. Aus dem Hauptprodukt des Shops wird eine
Vorlage (*Hat Varianten*) mit dem Artikelattribut der Optionen, aus jeder seiner Varianten eine
Variante dieser Vorlage mit ihrem Attributwert.

- Umgewandelt wird nur, was im Shop heute Hauptprodukt und Variante ist. Artikel, die sich nur
  ähnlich sehen, bleiben einzelne Artikel.
- Eine Familie wird ganz oder gar nicht umgewandelt. Fehlt zu einem ihrer Produkte der verknüpfte
  Shop-Artikel oder lehnt ERPNext einen der Artikel ab, bleibt sie, wie sie war, und die Datei
  nennt den Grund.
- **Der Lauf muss vor der ersten Lagerbuchung der Varianten laufen.** Mit Lagerbuchungen lässt
  ERPNext die Umwandlung nicht mehr zu.
- Die Vorlage übernimmt die Werte, die alle ihre Varianten gemeinsam haben, in den Feldern, die
  ERPNext beim Speichern einer Vorlage auf die Varianten kopiert. Sonst würde das nächste
  Speichern der Vorlage die Varianten überschreiben. Die Datei nennt die Felder.
- Die Option einer Variante wird ihr Attributwert und nicht zusätzlich eine Zeile in den
  *Shop-Eigenschaften*.

Danach übernimmt der Lauf die manuellen Cross-Selling-Listen der Produkte. Dynamische Listen
(Produktstreams) bleiben im Shop und werden nicht übernommen.

- Jede Liste gehört zu der **Shopware-Cross-Selling-Gruppe** mit ihrem Namen in der
  Standardsprache. Gibt es keine, legt der Lauf sie an, sobald er ein Produkt der Liste
  übernimmt, mit *Gegenseitig* nicht angehakt und einer *Position* in der Reihenfolge, in der er
  die Listen antrifft. Die Namen in den anderen *Unterstützten Sprachen* aus der ersten Liste
  einer Gruppe werden als **Shopware-Übersetzung** gespeichert.
- Eine Liste, die im Shop ausgeschaltet ist, wird nicht übernommen. Die erste Übertragung
  entfernt sie wie jede manuelle Liste, die ERPNext nicht kennt.
- Eine Liste, deren Name leer ist, länger als 140 Zeichen oder `<` oder `>` enthält, wird nicht
  übernommen.
- Die Produkte jeder Liste kommen in das *Shop-Cross-Selling* ihres Artikels, wenn die Tabelle
  dort leer ist: nach ihrer Reihenfolge im Shop, bei gleicher Position nach Artikelnummer.
  Gegenseitige Gruppen ergänzen dabei nichts an den aufgeführten Artikeln.
- Ein Produkt ohne Shop-Artikel und ein Produkt, das sich selbst aufführt, werden ausgelassen.
- Eine Variante bekommt nur die Listen, die sie im Shop selbst hat; die ihres Hauptprodukts
  stehen an der Vorlage. Hat eine Variante im Shop eigene Listen, zeigt sie nach der ersten
  Übertragung die Zeilen der Vorlage vor ihren eigenen.

| Ergebnis in der Datei | Bedeutung |
| --- | --- |
| Verknüpft | Das Produkt wurde gefunden und am Artikel gespeichert (*Shopware-Produkt-ID*). |
| Bereits verknüpft | War schon verknüpft, nichts geändert. |
| Text importiert | Ein Text in einer anderen Sprache wurde aus dem Shop als Übersetzung übernommen. Die Anmerkung nennt das Feld und die Sprache. |
| Text zu lang | Der Name einer Eigenschaftsgruppe oder Option im Shop ist länger, als das Feld in ERPNext fasst. Er wurde nicht übernommen und nicht gekürzt. |
| ID weicht ab, nicht geändert | Am Artikel steht eine andere Produkt-ID als im Shop, oder die ID steht schon an einem anderen Artikel. ERPNext ändert nichts; bitte prüfen. |
| Artikelattribut angelegt, verknüpft, bereits verknüpft | Die Eigenschaftsgruppe des Shops und ihr Artikelattribut. Die Anmerkung nennt den Namen, und den Namen im Shop, wenn er abweicht: Die nächste Übertragung benennt die Gruppe im Shop dann um. |
| Attributwert angelegt, verknüpft, bereits verknüpft | Dasselbe für eine Option der Gruppe. |
| Text beibehalten | ERPNext hat schon eine Übersetzung, die vom Text im Shop abweicht. Sie bleibt, und die nächste Übertragung sendet sie an den Shop. |
| Übersprungen: numerisches Artikelattribut | Ein Artikelattribut mit dem Namen der Gruppe ist numerisch und hat keine Werte. Die Gruppe wird nicht übernommen. |
| Shop-Eigenschaften importiert | Die Eigenschaften des Produkts stehen jetzt am Artikel. Die Anmerkung nennt die Anzahl. |
| Shop-Eigenschaften unvollständig | Nicht jede Eigenschaft des Produkts ließ sich zuordnen. Die Anmerkung nennt die Optionen. **Vor dem Übertragen klären**, sonst entfernt die Übertragung sie am Produkt. |
| In Vorlage und Varianten umgewandelt | Eine Zeile je Hauptprodukt. Die Anmerkung nennt die Varianten, die Felder, die die Vorlage von ihnen übernommen hat, und Felder, in denen sich die Varianten unterscheiden: Diese überschreibt das nächste Speichern der Vorlage. |
| Bereits umgewandelt | Vorlage und Varianten stimmen schon mit dem Shop überein, nichts geändert. |
| Varianten nicht umgewandelt | Die Anmerkung nennt den Grund: kein verknüpfter Shop-Artikel zu einer Produktnummer, eine Option ohne Attributwert, Lagerbuchungen an einem der Artikel oder die Meldung, mit der ERPNext einen Artikel abgelehnt hat. Ursache beheben und den Lauf wiederholen. |
| Anders umgewandelt, nicht geändert | Einer der Artikel ist in ERPNext schon Vorlage oder Variante, aber anders als im Shop. ERPNext ändert nichts; bitte prüfen. |
| Shop-Cross-Selling importiert | Die Cross-Selling-Listen des Produkts stehen jetzt am Artikel. Die Anmerkung nennt die Anzahl der Zeilen. |
| Cross-Selling-Liste nicht übernommen | Die Liste ist im Shop ausgeschaltet, oder ihr Name taugt nicht als Gruppenname. Die Anmerkung nennt den Grund und den Namen. Die erste Übertragung entfernt die Liste im Shop. |
| Shop-Cross-Selling unvollständig | Nicht jedes Produkt der Listen ließ sich übernehmen. Die Anmerkung nennt die Produkte ohne Shop-Artikel und ob das Produkt sich selbst aufführt. Ein ausgelassenes Produkt fehlt nach der ersten Übertragung in der Liste im Shop. |
| Shop-Bilder importiert | Die Bilder des Produkts stehen jetzt am Artikel. Die Anmerkung nennt die Anzahl. |
| Shop-Bilder nicht importiert | Ein Bild ließ sich nicht herunterladen; die Anmerkung nennt den Fehler. Der Artikel bleibt ohne Bilder, der nächste Lauf versucht es erneut. **Vor dem Übertragen klären**, sonst löscht die Übertragung die Bilder im Shop. |
| Artikel ohne Shop-Produkt | Shop-Artikel, zu dem es im Shop kein Produkt gibt. Er wird bei der Übertragung neu angelegt. |
| Shop-Produkt ohne Artikel | Produkt im Shop, zu dem es keinen Shop-Artikel gibt. ERPNext fasst es nicht an. |
| Shop-Kategorie nicht gefunden | Eine Shop-Kategorie hat eine *Shopware-Kategorie-ID*, die der Shop nicht kennt. Die Anmerkung nennt die Kategorie. Die nächste Übertragung legt sie mit dieser ID neu an; ist die ID falsch, vorher korrigieren. |

Zuletzt übernimmt der Lauf die Bilder der Produkte:

- Ein Artikel, dessen *Shop-Bilder* leer sind, bekommt die Bilder seines Produkts: ERPNext lädt
  jede Datei aus dem Shop herunter und legt sie als öffentliche Datei am Artikel ab, das Titelbild
  in Zeile 1, die übrigen in der Reihenfolge des Shops. Ein Bild, das der Shop nur verknüpft,
  bleibt eine Adresse. Lässt sich ein Bild nicht herunterladen, bekommt der Artikel keines.
- Eine Variante bekommt nur die Bilder, die sie im Shop selbst hat.
- Alt-Texte und Titel übernimmt der Lauf in die Zeilen mit demselben Bild (gleicher Inhalt oder
  gleiche Adresse), **nur wo ERPNext noch keinen Text hat**: den Text der Standardsprache in das
  Feld der Zeile, die anderen Sprachen als **Shopware-Übersetzung**. Ein Text, der dem Namen des
  Produkts in derselben Sprache gleicht, wird nicht übernommen, denn diesen Namen zeigt der Shop
  bei einem leeren Text ohnehin. Hat das Produkt in einer Sprache keinen eigenen Namen, gilt der
  Name in der Standardsprache.

Mit angehaktem *Kategoriebaum* übernimmt der Lauf zuletzt die Texte der Kategorien. Er legt keine
Shop-Kategorie an und verknüpft keine; er nimmt jede, die eine *Shopware-Kategorie-ID* hat:

- Name, Beschreibung, Meta-Titel, Meta-Beschreibung und Schlüsselwörter aus dem Shop kommen
  **nur dorthin, wo ERPNext noch keinen Text hat**: die Standardsprache in das Feld der Kategorie,
  die anderen Sprachen als **Shopware-Übersetzung**.
- Weicht ein Text in ERPNext vom Shop ab, bleibt er, und die Datei nennt ihn als „Text
  beibehalten“. Die Spalte *Artikelnummer* ist dabei leer, die Anmerkung nennt die Kategorie
  und das Feld.

Der Knopf kann jederzeit erneut gedrückt werden. Eine gespeicherte ID wird nie ersetzt, ein
vorhandener Text nie überschrieben.

## Bestellungen importieren

Der Import der Bestellungen wird im Reiter *Bestellungen* der Shopware-Einstellungen
eingeschaltet. Er liest nur und ändert im Shop nichts. Was dabei entsteht, steht in
[Bestellungen](shopware-bestellungen.md).

1. **Tabelle *Zahlungsarten* füllen:** eine Zeile je Zahlungsmethode des Shops, mit ihrem
   technischen Namen.
   - *Im Shop bezahlt* anhaken, wenn ein Zahlungsanbieter das Geld schon beim Bestellen einzieht.
   - *Vorlage Zahlungsbedingungen* bekommt der Auftrag zu einer Bestellung mit dieser
     Zahlungsmethode. Leer heißt: die Bedingungen des Kunden.

   Ein Beispiel:

   | *Zahlungsmethode* | *Im Shop bezahlt* | *Vorlage Zahlungsbedingungen* |
   | --- | --- | --- |
   | `payment_invoicepayment` (Rechnung) | nein | leer |
   | `payment_prepayment` (Vorkasse) | nein | Vorkasse |
   | `swag_paypal_paypal` (PayPal) | ja | PayPal |
   | `payment_StripePaymentsApp_stripePayment` (Karte) | ja | Kreditkarte |

2. ***Versandartikel* wählen:** der Artikel, mit dem die Versandkosten einer Bestellung im
   Auftrag stehen. Ein Dienstleistungsartikel ohne Lagerhaltung.
3. ***Bestellungen importieren ab* setzen**, speichern. Ab dem nächsten Lauf, in der
   Voreinstellung nach spätestens 15 Minuten, kommen die offenen Bestellungen, die ab diesem Zeitpunkt aufgegeben wurden. Ältere
   Bestellungen liest ERPNext nie.

Solange *Bestellungen importieren ab* leer ist, wird nichts importiert.

*Im Shop bezahlt* entscheidet, wann eine Bestellung erscheint: Mit Haken erst, wenn die Zahlung
eingegangen ist, sonst sofort. Fehlt der Haken bei einem Zahlungsanbieter wie PayPal, erscheinen auch abgebrochene
Bestellvorgänge als Bestellung.

Eine Zahlungsmethode, die in der Tabelle fehlt, hält den Import nicht auf: Die Bestellung kommt
an und zeigt einen *Übertragungsfehler*, der die Methode nennt. Ein Auftrag lässt sich aus ihr erst
anlegen, wenn die Methode eingetragen ist.

Wer Bestellungen bearbeitet, braucht die Rolle Vertriebsbenutzer oder Vertriebsleiter.

## Zahlungen aus dem Shop buchen

Für eine Zahlungsmethode, die *Im Shop bezahlt* ist, kann ERPNext die Zahlung des Kunden buchen,
sobald der Auftrag gebucht wird. Was dabei entsteht, steht unter
[Zahlung aus dem Shop](shopware-bestellungen.md#zahlung-aus-dem-shop).

1. **Verrechnungskonto anlegen:** je Zahlungsanbieter ein Konto, auf dem das Geld steht, bis der
   Anbieter es auszahlt. Welches Konto das ist, legt die Buchhaltung fest.
   Es wird in der Währung der Bestellungen geführt, sonst legt ERPNext keine Zahlung an.
2. **Konto an der Zahlungsweise eintragen:** in der **Zahlungsweise**, etwa „PayPal“ oder
   „Kreditkarte“, das Konto als *Standardkonto* für das Unternehmen.
3. **Zahlungsweise in der Tabelle *Zahlungsarten* eintragen,** in der Zeile der Zahlungsmethode,
   speichern.

Ab dann bekommt jeder Auftrag zu einer bezahlten Bestellung dieser Methode beim Buchen seine
Zahlung. Aufträge, die schon gebucht sind, bekommen nur dann noch eine, wenn der Shop die
Bestellung erst danach als bezahlt meldet. Ist die Spalte leer, wird für diese Methode nichts
gebucht. Die Einstellungen lassen eine *Zahlungsweise* nur bei *Im Shop bezahlt* zu, und nur mit
Standardkonto.

Die Auszahlung des Anbieters und seine Gebühren bucht die Buchhaltung gegen das Verrechnungskonto.

An der ersten echten Bestellung je Zahlungsanbieter prüfen:

- **Zahlungsreferenz:** Steht im Kopf der Bestellung die Nummer, die auch im Auszahlungsbericht
  des Anbieters steht? Bei PayPal ist das der Transaktionscode der Zahlung, bei Stripe die Nummer
  der Zahlung (`pi_…`). Liefert der Shop keine, steht in der Zahlung die Bestellnummer.
- **Bezahlt am:** ERPNext liest den Zeitpunkt aus dem Statusverlauf des Shops. Darf die
  Integration den Statusverlauf nicht lesen, scheitert der Import bezahlter Bestellungen, und das
  Fehlerprotokoll zeigt es.
- **Karte mit getrennter Reservierung und Abbuchung:** Die Zahlung wird erst gebucht, wenn der
  Shop „Bezahlt“ meldet, also nach der Abbuchung.

## Bestellstatus übertragen

*Bestellstatus automatisch übertragen* im Reiter *Bestellungen* schreibt den Stand
der importierten Bestellungen in den Shop: in Bearbeitung, versandt, abgeschlossen, storniert.
Was wann geschrieben wird, steht in [Bestellungen](shopware-bestellungen.md#status-im-shop). Die
Übertragung läuft mit dem Import der Bestellungen und hat keinen eigenen Abstand. Solange der
Haken fehlt, schreibt ERPNext keinen Bestellstatus.

Vor dem Einschalten:

- **Die Flows im Shop ansehen.** Bei jedem Statuswechsel verschickt der Shop die E-Mail, die
  sein Flow dafür vorsieht. ERPNext verschickt keine und unterdrückt keine.
- **Beim Einschalten wird nachgezogen.** Jede importierte Bestellung, deren Stand im Shop
  zurückliegt, bringt der nächste Lauf auf den Stand von ERPNext, und der Shop verschickt dafür
  seine E-Mails. Wer das vermeiden will, schaltet die Übertragung zusammen mit dem Import ein.
- **Nur eine Stelle schreibt den Status.** Schreibt ihn eine andere Schnittstelle, diese
  zuerst abschalten.

## Bestand übertragen

Der Bestand ist der letzte Schritt: Die Produkte müssen verknüpft sein, der Import der
Bestellungen muss laufen (ohne ihn lässt sich *Bestand automatisch übertragen* nicht anhaken),
und der Lagerbestand in ERPNext muss stimmen. Wie die Zahl entsteht, steht in
[Artikel übertragen](shopware.md).

1. ***Shop-Lager* eintragen** (Reiter *Lager*): die Lager, aus denen der Shop verkauft. Ein
   Lager zählt zusammen mit allen Lagern darunter. Lager mit Ware, die der Shop nicht verkaufen
   soll, etwa gesperrte Ware, gehören nicht hinein.
2. **Bestand jetzt übertragen.** Der Knopf überträgt einmal jede Zahl und meldet, für wie viele
   Produkte. Im Shop an einigen Produkten prüfen.
3. ***Bestand automatisch übertragen* anhaken** (Reiter *Lager*), speichern.
   Ab dann geht im eingestellten Abstand jede geänderte Zahl an den Shop.

Vorher klären:

- **Die erste Übertragung überschreibt jeden Bestand im Shop.** Ein Artikel ohne Bestand in
  ERPNext steht danach mit 0 im Shop. Ist er auf *Abverkauf* gesetzt, kann er nicht mehr bestellt
  werden.
- **Offene Bestellungen von vor *Bestellungen importieren ab*** kennt ERPNext nicht. Der Shop hat
  ihre Menge abgezogen, ERPNext nicht. Sie vorher als Aufträge in ERPNext buchen, sonst gibt die
  Übertragung ihre Menge wieder frei.
- **Das Lager der Aufträge muss ein Shop-Lager sein.** Ein Auftrag reserviert in dem Lager, das
  in seiner Zeile steht, in der Regel dem Standardlager. Liegt es außerhalb der *Shop-Lager*,
  zieht der gebuchte Auftrag nichts mehr ab.

**Bestand jetzt übertragen** funktioniert auch ohne den Haken, sobald *Shop-Lager* und
*Bestellungen importieren ab* gesetzt sind, und kann jederzeit gedrückt werden, etwa wenn eine
Zahl im Shop von Hand geändert wurde. Auch der Knopf importiert zuerst die Bestellungen.

## Wie oft übertragen wird

In den Reitern *Produkte*, *Bestellungen* und *Lager* steht bei der jeweiligen Übertragung der
*Abstand in Minuten* und, wann sie zuletzt gelaufen ist (*Letzter Lauf*). Der Abstand ist ein Vielfaches von
5. ERPNext prüft alle 4 Minuten, was fällig ist; eine Übertragung läuft deshalb bis zu 2 Minuten
früher oder später als eingestellt, bei 15 Minuten etwa alle 16, bei 30 alle 28.

| Übertragung | Voreinstellung und Empfehlung | Bei größerem Abstand |
| --- | --- | --- |
| Import der Bestellungen | 15 | Neue Bestellungen erscheinen später. |
| Übertragung der Produkte | 30 | Änderungen am Artikel stehen später im Shop. |
| Übertragung des Bestands | 15 | Der Shop verkauft länger Bestand, den ERPNext anderswo schon vergeben hat, etwa durch einen Auftrag am Telefon. |

Ein kürzerer Abstand braucht mehr Rechenzeit, auch wenn sich nichts geändert hat; übertragen
wird immer nur, was sich geändert hat. Eine Bestandsübertragung importiert immer zuerst die
Bestellungen, auch wenn deren Abstand größer ist.
Sonst gäbe sie die Menge einer Bestellung wieder frei, die der Shop schon abgezogen hat.
Der Bestellstatus wird bei jedem Import der Bestellungen mit übertragen.

## Protokoll

Was ERPNext an den Shop sendet und was dabei scheitert, steht in der Liste
**Integrationsanfrage**. **Protokoll anzeigen** in den Shopware-Einstellungen öffnet sie,
gefiltert auf den *Dienst* „Shopware“. Nur Systemverwalter sehen sie.

Eine Zeile entsteht für

- jede Anfrage, die im Shop etwas ändert (Produkte, Bestand, Bestellstatus), mit dem, was
  gesendet wurde, und
  der Antwort des Shops,
- jede Anfrage, die scheitert, weil der Shop sie ablehnt oder nicht erreichbar ist,
- jede Bestellung, die sich nicht importieren lässt, mit der Bestellung, wie der Shop sie
  geliefert hat.

Eine Abfrage, die gelingt, hinterlässt keine Zeile. Zugangsdaten stehen nie im Protokoll.

| Feld | Inhalt |
| --- | --- |
| *Beschreibung der Anfrage* | die Übertragung: „Order“ (Bestellungen), „Item“ (Produkte), „Stock“ (Bestand) oder „Other“ (Verbindung prüfen, Verknüpfen, Vergleich) |
| *Status* | „Abgeschlossen“ oder „Fehlgeschlagen“ |
| *URL* | Methode und Pfad der Anfrage |
| *Anfragedaten* | was ERPNext gesendet hat |
| *Ausgabe* | die Antwort des Shops, bei einer Bestellung die Bestellung selbst |
| *Fehler* | die Fehlermeldung |

- **Zeilen zu einem Artikel:** **Shop-Protokoll** am Artikel zeigt jede Zeile, in der sein
  Produkt vorkommt, auch wenn die Anfrage viele Produkte enthielt.
- **Zeilen zu einer Bestellung:** **Shop-Protokoll** an der Shopware-Bestellung zeigt jede
  Statusänderung, die ERPNext für sie an den Shop gesendet hat, und einen gescheiterten Import.
- **Zeilen erscheinen verzögert.** ERPNext schreibt sie gesammelt zu jeder Viertelstunde, also
  bis zu 15 Minuten nach der Anfrage. Sind die geplanten Aufgaben des Systems angehalten,
  erscheint keine.
- **Aufbewahrung:** 90 Tage. Der Wert steht in den **Protokolleinstellungen** und gilt für alle
  Integrationsanfragen des Systems.
- Das Fehlerprotokoll bleibt daneben bestehen. Es nennt die Stelle im Programm, das Protokoll
  hier die Daten.

***Alle Anfragen protokollieren*** (Abschnitt *Protokoll* der Shopware-Einstellungen) schreibt
für jede Anfrage eine Zeile, auch für jede Abfrage, mit der vollständigen Antwort. Das Protokoll
enthält dann Kundendaten aus den Bestellungen und wächst schnell. Gedacht ist der Haken für
Tests und für die Fehlersuche, etwa wenn eine Bestellung ohne Fehlermeldung nicht ankommt.
Danach wieder abwählen.

## Nach einem Update

Lernt die Übertragung mit einem Update neue Angaben, etwa Varianten, stehen diese
zunächst nur im Shop. Eine Übertragung vor dem Verknüpfen würde sie dort entfernen, weil sie am
Artikel noch fehlen. Die Reihenfolge ist dann:

1. Vor dem Update *Produkte automatisch übertragen* abwählen und speichern.
2. Das Update einspielen.
3. In den **Shopware-Einstellungen** die *Unterstützten Sprachen* prüfen. Ohne Standardsprache
   bricht jede Übertragung mit einer Meldung ab.
4. **Vorhandene Produkte verknüpfen**. Der Lauf übernimmt die neuen Angaben aus dem Shop.
5. **Produkte mit Shop vergleichen** und die Datei prüfen.
6. *Produkte automatisch übertragen* wieder anhaken.

Zwischen Schritt 2 und 4 auch an einzelnen Artikeln nicht **Jetzt an Shop übertragen** drücken.

## Erweiterungen durch andere Apps

Für Administratoren und Entwickler: Andere Apps können die Übertragung über drei Hooks in ihrer
`hooks.py` ergänzen.

- `shopware_product_payloads`: ändert die Daten eines Produkts, bevor ERPNext sie an den Shop
  sendet oder vergleicht, etwa um ein Zusatzfeld des Shops zu füllen. Die Funktion kann einen
  Artikel auch zurückhalten; der Grund steht dann in *Fehler bei Übertragung an Shop*.
- `shopware_address_fields`: füllt weitere Felder der **Adresse**, die ERPNext aus einer
  Shop-Bestellung anlegt. Diese Felder zählen mit, wenn ERPNext eine vorhandene Adresse des Kunden
  sucht, und haben im Vergleich der Bestellung eine eigene Zeile.
- `shopware_order_comparison`: ändert die Zeilen im Vergleich einer Bestellung, bevor ERPNext sie
  zeigt und auf Abweichungen prüft. Die Funktion kann Zeilen ändern, entfernen oder ergänzen, etwa
  die Zeile *Empfänger* weglassen, wenn der Adresstitel nicht der Empfänger ist.

Felder, die eine App über `shopware_product_payloads` ergänzt, zeigt der
[Vergleich mit dem Shop](shopware-vergleich.md) nicht.

## Kopien des Systems

Beim Anhaken von *Aktiviert* merkt sich ERPNext in *Aktiviert auf Site*, auf welchem System die
Verbindung eingerichtet wurde. Wird die Datenbank auf ein anderes System kopiert (Testsystem,
Sicherung), erreicht die Kopie den Shop nicht: Die Einstellungen zeigen einen roten Hinweis, und
jede Anfrage wird abgelehnt.

Soll die Kopie bewusst mit einem Shop arbeiten, etwa mit einem Test-Shop: Zugangsdaten dieses
Shops eintragen, *Aktiviert* abwählen, speichern, wieder anhaken, speichern.

## Abschalten

- *Produkte automatisch übertragen* abwählen: Es werden keine Produkte mehr von selbst übertragen.
  Verbindung, Vergleich und **Jetzt an Shop übertragen** am Artikel funktionieren weiter. Eine
  Übertragung, die gerade läuft, läuft zu Ende.
- *Bestand automatisch übertragen* abwählen: Der Bestand im Shop bleibt, wie er ist, und folgt
  ERPNext nicht mehr. Der Shop zieht Bestellungen weiter selbst ab.
- *Bestellstatus automatisch übertragen* abwählen: Der Stand der Bestellungen im Shop bleibt,
  wie er ist, und wird dort von Hand gepflegt.
- *Bestellungen importieren ab* leeren: Es werden keine Bestellungen mehr importiert. Die
  vorhandenen bleiben, wie sie sind. Das geht nur, wenn *Bestand automatisch übertragen*
  abgewählt ist.
- *Aktiviert* abwählen: ERPNext spricht nicht mehr mit dem Shop.
