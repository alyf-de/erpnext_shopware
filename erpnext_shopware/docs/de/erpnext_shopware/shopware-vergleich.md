---
title: Shopware — Vergleich mit dem Shop
order: 53
roles: [System Manager]
---

**Produkte mit Shop vergleichen** in den **Shopware-Einstellungen** zeigt, was eine Übertragung
im Shop ändern würde, **ohne etwas zu ändern**. Der Vergleich ist die Prüfung vor dem ersten
Übertragen und lässt sich auch später jederzeit wiederholen, etwa wenn im Shop von Hand etwas
geändert wurde.

## Ablauf

1. **Produkte mit Shop vergleichen** anklicken. Der Vergleich läuft im Hintergrund.
2. Am Ende kommt eine Meldung mit den Zahlen: Artikel mit und ohne Abweichungen, übersprungene
   Artikel und die Zahl der Abweichungen je Feld.
3. Die Ergebnisdatei hängt an den Shopware-Einstellungen, in der Seitenleiste unter *Anhänge*. Sie heißt
   `shopware-compare-` mit Datum und Uhrzeit und ist eine CSV-Datei. Ist unter
   *ERPNext pflegt* der *Kategoriebaum* angehakt, hängt daneben eine zweite Datei
   `shopware-compare-categories-`, siehe [Kategorien](#kategorien).

<!-- screenshot: images/shopware-vergleich-1.png — Meldung nach dem Vergleich mit den Zahlen je Feld, daneben der Anhang in den Shopware-Einstellungen -->

## Die Datei lesen

Jede Zeile ist **eine Abweichung an einem Artikel**. Ein Artikel ohne Abweichung steht nicht in
der Datei.

| Spalte | Inhalt |
| --- | --- |
| Artikel-Code | der Artikel in ERPNext |
| Shopware-ID | das Produkt im Shop |
| Feld | welche Angabe abweicht, siehe unten |
| Wert in ERPNext | was die Übertragung in den Shop schreiben würde |
| Wert im Shop | was heute im Shop steht |

Nach der Übertragung steht im Shop der *Wert in ERPNext*. Soll der Wert aus dem Shop bleiben,
muss er vorher in ERPNext eingetragen werden.

## Die Felder

| Feld in der Datei | Bedeutung |
| --- | --- |
| `name …` | Name je Sprache der *Unterstützten Sprachen*, etwa `name de-DE` |
| `description …` | Beschreibung je Sprache |
| `metaTitle …`, `metaDescription …` | Meta-Titel und Meta-Beschreibung je Sprache |
| `price` | Preis: Währung, netto, brutto |
| `active` | aktiv oder inaktiv |
| `taxId` | Steuersatz |
| `deliveryTimeId` | Lieferzeit. Ohne *Lieferstatus* am Artikel wird sie nicht verglichen. |
| `restockTime` | Wiederauffüllzeit in Tagen |
| `isCloseout` | Abverkauf |
| `maxPurchase` | maximale Bestellmenge |
| `categories` | Kategorien |
| `properties` | Eigenschaften |
| `parentId` | Hauptprodukt einer Variante |
| `options` | Attributwerte einer Variante |
| `configuratorSettings` | wählbare Werte am Hauptprodukt |
| `crossSellings` | manuelle Cross-Selling-Listen: je Liste ihr Name in der Standardsprache und ihre Produkte. Reihenfolge und Position zählen nicht als Abweichung, dynamische Listen werden nicht verglichen. |
| `images` | Bilder in ihrer Reihenfolge: je Bild die Prüfsumme seines Inhalts, bei einem verknüpften Bild seine Adresse |
| `cover` | Titelbild, ebenso angegeben |
| `image alt …`, `image title …` | Alt-Text und Titel der Bilder je Sprache, als Bildnummer und Text; Bilder ohne Text fehlen |
| `visibilities` | Verkaufskanäle, in denen das Produkt sichtbar ist |
| `rule prices` | Anzahl der Preise je Kundengruppe am Produkt |
| `listPrice`, `regulationPrice` | Streichpreis und vorheriger Preis im Shop |

Steuersatz, Lieferzeit, Kategorien, Eigenschaften, Hauptprodukt, Attributwerte, Verkaufskanäle
und die Produkte der Cross-Selling-Listen stehen mit ihrer Shopware-Kennung in der Datei, nicht
mit ihrem Namen. Es genügt zu sehen, **dass** sie abweichen; den Artikel dazu in
ERPNext öffnen.

Die Felder eines Teils, der in den **Shopware-Einstellungen** unter *ERPNext pflegt* nicht
angehakt ist, fehlen in der Datei: `images`, `cover`, `image alt …` und `image title …` für die
Bilder, `crossSellings`, `categories`, `properties` sowie `description …`, `metaTitle …` und
`metaDescription …` für die Texte. Siehe
[Was ERPNext pflegt](shopware-einrichtung.md#was-erpnext-pflegt).

In der Spalte *Feld* stehen außerdem zwei Hinweise, die keine Abweichung sind:

| Feld | Bedeutung |
| --- | --- |
| Übersprungen | Der Artikel kann nicht übertragen werden. Der Grund steht in *Wert in ERPNext*. Die Meldungen erklärt [Artikel übertragen](shopware.md). |
| Neues Produkt | Der Shop kennt den Artikel noch nicht. Er wird bei der Übertragung angelegt. |

## Kategorien

Mit angehaktem *Kategoriebaum* vergleicht ERPNext auch die **Shop-Kategorien** mit den Kategorien
des Shops und schreibt die Abweichungen in die zweite Datei. Es sind genau die Angaben, die die
nächste Übertragung senden würde. Die Meldung am Ende nennt die Zahl der neuen Kategorien, der
Kategorien mit Abweichungen und der Abweichungen, die eine Adresse ändern.

| Spalte | Inhalt |
| --- | --- |
| Shop-Kategorie | die Kategorie in ERPNext; leer bei einer Kategorie, die nur der Shop hat |
| Shopware-ID | die Kategorie im Shop |
| Feld | welche Angabe abweicht |
| Wert in ERPNext | was die Übertragung in den Shop schreiben würde |
| Wert im Shop | was heute im Shop steht |
| Ändert die Adresse | „Ja“, wenn die Übertragung die Adresse der Kategorie und ihrer Unterkategorien im Shop ändert. Die alte Adresse leitet dann weiter. |

| Feld in der Datei | Bedeutung |
| --- | --- |
| `name …` | Name je Sprache. Ändert die Adresse. |
| `description …` | Beschreibung je Sprache. Steht nur da, solange ERPNext sie seit ihrer Änderung noch nicht übertragen hat; danach schreibt der Shop das HTML um, und ein Unterschied bedeutet nichts mehr. |
| `metaTitle …`, `metaDescription …`, `keywords …` | Meta-Titel, Meta-Beschreibung und Schlüsselwörter je Sprache |
| `parentId` | übergeordnete Kategorie, als Shopware-ID. Ändert die Adresse. |
| `afterCategoryId` | Platz unter den Geschwistern: die Kategorie, nach der sie steht. Betrifft auch Kategorien, die nur der Shop hat. |
| `active` | aktiv oder inaktiv |
| `visible` | in der Navigation sichtbar |
| Neue Kategorie | Der Shop kennt die Kategorie noch nicht. Die Übertragung legt sie an. Ist es eine, die der Shop schon unter anderer ID hat, vorher ihre *Shopware-Kategorie-ID* eintragen. |

## Was beim ersten Vergleich zu erwarten ist

- **`visibilities` und `rule prices`**, wenn Produkte im Shop in weiteren Verkaufskanälen
  sichtbar sind oder Preise je Kundengruppe haben. Beides entfernt die Übertragung absichtlich.
- **`metaTitle` und `metaDescription`**, wenn die SEO-Texte nur in ERPNext stehen. Der Shop
  bekommt sie mit der Übertragung.
- **Texte, die sich nur in der Schreibweise unterscheiden**, erscheinen nicht: Leerzeichen,
  Zeilenumbrüche am Anfang und Ende und leere `<div>`-Elemente werden nicht als Abweichung gezählt.

## Worauf zu achten ist

- **`price`**: Jede Zeile einzeln prüfen. Nach der Übertragung gilt der Preis aus ERPNext.
- **`name` und `description` in der Standardsprache**: Hier hat jemand im Shop oder in ERPNext etwas
  geändert. Entscheiden, welcher Text gilt, und ihn in ERPNext eintragen.
- **Leerer *Wert in ERPNext***: Die Übertragung leert das Feld im Shop. Soll der Text bleiben,
  ihn in ERPNext eintragen.
- **`active`**: Ein Artikel, der in ERPNext aktiv und im Shop inaktiv ist, wird mit der
  Übertragung im Shop sichtbar.
- **`categories`**: Ein Shop-Artikel ohne *Shop-Kategorien* verliert im Shop alle Kategorien.
- **`properties`**: Ein Artikel ohne *Shop-Eigenschaften* verliert im Shop alle Eigenschaften.
  Vorher **Vorhandene Produkte verknüpfen** ausführen, das übernimmt sie aus dem Shop.
- **`crossSellings`**: Ein Artikel ohne *Shop-Cross-Selling* verliert im Shop seine manuellen
  Cross-Selling-Listen; eine Variante ohne eigene Zeilen zeigt dann die ihres Hauptprodukts.
  **Vorhandene Produkte verknüpfen** übernimmt die Listen aus dem Shop.
- **`images`**: Ein Artikel ohne *Shop-Bilder* verliert im Shop alle Bilder.
  **Vorhandene Produkte verknüpfen** übernimmt sie aus dem Shop. Weicht nur die Prüfsumme eines
  Bildes ab, liegt in ERPNext eine andere Fassung derselben Datei; die Übertragung lädt sie hoch
  und ersetzt das Bild im Shop.
- **`listPrice`, `regulationPrice`**: Streichpreise im Shop gehen mit der Übertragung verloren.
- **Übersprungen**: Diese Artikel bleiben im Shop, wie sie sind, bis die Ursache behoben ist.

## Nach der ersten Übertragung

Ein erneuter Vergleich sollte nur noch die übersprungenen Artikel zeigen. Taucht später wieder
eine Abweichung auf, wurde im Shop etwas von Hand geändert. Mit **Jetzt an Shop übertragen** am
Artikel stellt ERPNext seinen Stand wieder her.
