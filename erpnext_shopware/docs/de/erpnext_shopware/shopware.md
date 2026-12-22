---
title: Shopware — Artikel übertragen
order: 50
roles: [Desk User]
---

ERPNext überträgt die Artikeldaten an den Shop. **ERPNext führt**: Was am Artikel steht,
steht nach etwa 30 Minuten (Voreinstellung) auch im Shop. Im Shop selbst werden diese Angaben nicht
gepflegt, eine Änderung dort würde bei der nächsten Übertragung überschrieben.

Einrichtung und erste Inbetriebnahme stehen in [Einrichtung](shopware-einrichtung.md), der
Vergleich vor dem ersten Übertragen in [Vergleich mit dem Shop](shopware-vergleich.md).

## Shopware in der Navigation

Im Dock von ERPNext steht neben Vertrieb und Lager der Eintrag **Shopware**. Er öffnet die
Startseite und die Seitenleiste mit den Bestellungen, den daraus angelegten Aufträgen, den
Shop-Artikeln und der Einrichtung.

Die Startseite zählt, was Aufmerksamkeit braucht. Ein Klick auf eine Zahl öffnet die Liste dazu:

| Zahl | Was gezählt wird |
| --- | --- |
| *Neue Bestellungen* | Bestellungen mit dem Status „Neu“ |
| *Importfehler bei Bestellungen* | Bestellungen mit einem Eintrag in *Übertragungsfehler*. Abgeschlossene, abgelehnte und im Shop stornierte zählen nicht. |
| *Fehler bei der Statusübertragung* | Bestellungen, deren Status nicht an den Shop ging |
| *Übertragungsfehler bei Artikeln* | Artikel mit einem Eintrag in *Fehler bei Übertragung an Shop* |
| *Fehler bei der Bestandsübertragung* | Artikel mit einem Eintrag in *Fehler bei Bestandsübertragung an Shop* |

Den Eintrag sieht, wer eine der Rollen Vertriebsbenutzer, Vertriebsleiter, Artikel-Manager oder
System-Manager hat. In der Seitenleiste steht für jeden nur, was er öffnen darf.

Ist das Dock angepasst, erscheint der Eintrag dort nicht von selbst: im Benutzermenü
**Dock verwalten** öffnen, beim Eintrag *Shopware* auf das Auge klicken und speichern. Ist das
Dock für alle angepasst, macht das ein Arbeitsbereich-Manager und wählt vorher in der Auswahl oben
rechts im Dialog *Für alle*.

## So kommt eine Änderung in den Shop

1. Artikel öffnen, im Reiter **Shopware** oder in den Stammdaten ändern, **speichern**.
2. Warten. Etwa alle 30 Minuten (Voreinstellung) überträgt ERPNext die Artikel, an denen sich seit der letzten
   Übertragung etwas geändert hat.
3. Wer nicht warten will: **Jetzt an Shop übertragen** oben am Artikel. Der Knopf überträgt
   genau diesen Artikel sofort. Ungespeicherte Änderungen müssen vorher gespeichert sein.

Im Abschnitt *Shop-Status* steht danach bei *Zuletzt an Shop übertragen* der Zeitpunkt.

<!-- screenshot: images/shopware-artikel-1.png — Artikel, Reiter „Shopware“, Abschnitt „Shop-Status“ mit „Zuletzt an Shop übertragen“ und dem Knopf „Jetzt an Shop übertragen“ -->

## Welche Artikel übertragen werden

| Am Artikel | Im Shop |
| --- | --- |
| *Ist Shopware-Artikel* und *Im Shop aktiv* angehakt, Artikel nicht deaktiviert | Produkt ist aktiv und sichtbar |
| *Im Shop aktiv* abgewählt oder Artikel deaktiviert | Produkt wird inaktiv, bleibt aber bestehen |
| *Ist Shopware-Artikel* abgewählt | Produkt wird inaktiv, bleibt aber bestehen |
| Neuer Shop-Artikel, den der Shop noch nicht kennt | Produkt wird angelegt, mit Bestand 0 |

Im Shop wird **kein Produkt gelöscht**. Ein Produkt, das nicht mehr verkauft werden soll, wird inaktiv.

## Was übertragen wird

| Angabe im Shop | Quelle in ERPNext |
| --- | --- |
| Produktnummer | *Shop-Produktnummer* |
| Aktiv | *Im Shop aktiv*, und der Artikel ist nicht deaktiviert |
| Preis | Artikelpreis in der *Preisliste* der **Shopware-Einstellungen**, netto. Den Bruttopreis rechnet ERPNext aus dem Steuersatz. Eine Vorlage bekommt den niedrigsten Preis ihrer Varianten, siehe [Varianten](#varianten). |
| Steuersatz | der Satz zur Artikelsteuervorlage des Artikels, sonst seiner Artikelgruppe oder einer Gruppe darüber, aus der Tabelle *Steuern* der **Shopware-Einstellungen**. Siehe [Steuersätze im Shop](shopware-einrichtung.md#steuersatze-im-shop). |
| Lieferzeit | *Lieferstatus*, eine **Shopware-Lieferzeit**. Leer: Der Shop behält seine Lieferzeit. |
| Wiederauffüllzeit | *Wiederauffüllzeit in Tagen* |
| Abverkauf | *Abverkauf* |
| Maximale Bestellmenge | *Max. Verkaufsmenge*. 0 heißt: keine Grenze. |
| Kategorien | *Shop-Kategorien* |
| Eigenschaften (die Filter im Shop) | *Shop-Eigenschaften*, siehe [Eigenschaften](#eigenschaften) |
| Cross-Selling (manuelle Produktlisten) | *Shop-Cross-Selling*, siehe [Cross-Selling](#cross-selling) |
| Bilder, Titelbild, Alt-Text und Titel der Bilder | *Shop-Bilder*, siehe [Bilder](#bilder) |
| Hauptprodukt, Variante und wählbare Werte | *Hat Varianten*, *Variante von* und die Attributwerte der Varianten, siehe [Varianten](#varianten) |
| Name | *Artikelname* |
| Beschreibung | *Beschreibung* |
| Meta-Titel, Meta-Beschreibung | *Meta-Titel* und *Meta-Beschreibung* im Abschnitt *SEO und Suche* |

Name, Beschreibung, Meta-Titel und Meta-Beschreibung gehen in jeder Sprache an den Shop, siehe
[Texte in anderen Sprachen](#texte-in-anderen-sprachen).

Kategorien, Eigenschaften, Cross-Selling, Bilder sowie Beschreibung, Meta-Titel und
Meta-Beschreibung werden nur übertragen, wenn der Teil in den **Shopware-Einstellungen** unter
*ERPNext pflegt* angehakt ist. Ohne Haken pflegt ihn der Shop: Was am Artikel dazu steht, wird
nicht übertragen, und im Shop bleibt er, wie er ist. Siehe
[Was ERPNext pflegt](shopware-einrichtung.md#was-erpnext-pflegt).

Übertragen wird der Preis aus der *Preisliste* der **Shopware-Einstellungen**. Er gilt in der
Einheit, in der er dort steht. Steht dort etwa der Preis einer
Packung, verkauft der Shop die Packung zu diesem Preis.

Die *Shop-Produktnummer* im Abschnitt *Shop-Status* ist die Produktnummer im Shop. Bleibt sie leer,
trägt ERPNext beim Speichern eines Shop-Artikels die Artikelnummer ein. Werden Artikel über einen
Nummernkreis benannt, ist das dessen Nummer. Danach bleibt die *Shop-Produktnummer*, wie sie ist,
auch wenn der Artikel umbenannt wird; sie lässt sich von Hand oder per Skript ändern. Unter den
Shop-Artikeln darf jede Produktnummer nur einmal vorkommen: Ein Artikel mit der Nummer eines
anderen lässt sich nicht speichern, die Meldung nennt den anderen.

## Texte in anderen Sprachen

Die Felder am Artikel enthalten den Text in der Standardsprache. Die Texte in den
anderen *Unterstützten Sprachen* der **Shopware-Einstellungen** sind **Shopware-Übersetzungen**.

**Ansehen und ändern:** Am gespeicherten Artikel steht neben *Artikelname*, *Beschreibung*,
*Meta-Titel*, *Meta-Beschreibung* und *Suchbegriffe* eine Weltkugel. Dahinter stehen die Kürzel
der Sprachen, in denen es eine Übersetzung gibt, etwa „en fr“. Ein Klick öffnet den Text in der
Standardsprache und darunter ein Eingabefeld je Sprache. Übersetzung eintragen und speichern;
ein geleertes Feld löscht die Übersetzung. Der Artikel selbst muss dafür nicht gespeichert
werden. Die **Shop-Kategorie** hat dieselbe Weltkugel an *Kategoriename*, *Beschreibung*,
*Meta-Titel*, *Meta-Beschreibung* und *Schlüsselwörter*, die **Shopware-Cross-Selling-Gruppe** an
*Gruppenname*. Für *Alt-Text* und
*Titel* der Bilder steht die Weltkugel an der Tabelle *Shop-Bilder*, siehe [Bilder](#bilder).

**Im Shop:** Eine geänderte Übersetzung geht mit der nächsten Übertragung an den Shop, wie ein
geändertes Feld. Fehlt eine Übersetzung, wird der Text in dieser Sprache leer übertragen, und der
Shop zeigt den Text der Standardsprache.

**Viele auf einmal:** Die Seite **Übersicht Shopware-Übersetzungen** zeigt alle übersetzbaren Texte
in einer Tabelle: eine Zeile je Datensatz und Feld, eine Spalte je Sprache. Sie ist über
die Suchleiste erreichbar und über *Übersetzungsübersicht* in den **Shopware-Einstellungen**.

- Filter: *DocType*, *Feld*, *Dokument* (sucht in Nummer und Name) und *Übersetzung fehlt*, in
  mindestens einer oder in einer bestimmten Sprache.
- Kurze Texte direkt in der Zelle ändern. Gespeichert wird beim Verlassen der Zelle; eine geleerte
  Zelle löscht die Übersetzung.
- Bei einer *Beschreibung* zeigt die Zelle den Anfang des Textes. Ein Klick öffnet denselben
  Dialog wie die Weltkugel am Artikel.
- Ein Text aus einer Tabelle des Datensatzes trägt in der Spalte *Feld* die Nummer seiner Zeile.
- Von den Artikeln stehen nur Shop-Artikel in der Liste. Ein Text, der in der Standardsprache
  leer ist, fehlt. Es werden 100 Zeilen geladen, *Mehr laden* holt die nächsten.
- Wer mit dem Filter *Übersetzung fehlt* Übersetzungen einträgt und dann *Mehr laden* wählt,
  überspringt Zeilen. Den Filter neu setzen zeigt sie wieder.

**Per Datenimport:** Übersetzungen lassen sich auch über den Datenimport für **Shopware-Übersetzung**
anlegen, eine Zeile je Datensatz, Feld und Sprache. Für einen Artikel steht in
*Referenz DocType* „Item“, in *Referenzname* die Artikelnummer und in *Feldname* eines von
`item_name`, `description`, `custom_shop_meta_title`, `custom_shop_meta_description`,
`custom_shop_keywords`. Für eine Shop-Kategorie sind es `category_name`, `description`,
`meta_title`, `meta_description` und `keywords`, für eine Shopware-Cross-Selling-Gruppe `group_name`. Für ein Bild steht in
*Referenz DocType* „Item Shop Image“, in *Referenzname* die ID seiner Zeile und in *Feldname*
`alt` oder `title`. Vorhandene
Übersetzungen ändert der Import nur über ihre ID: erst exportieren, dann mit „Bestehende
Datensätze aktualisieren“ importieren.

## Shop-Kategorien

Die Kategorien des Shops stehen in ERPNext als Baum der **Shop-Kategorie**.

**Artikel zuordnen:** am Artikel im Reiter **Shopware** in *Shop-Kategorien*, oder von der
Kategorie aus:

- Die gespeicherte **Shop-Kategorie** zeigt unten im Abschnitt *Artikel* die Artikel, die ihr
  direkt zugeordnet sind, ohne die der Unterkategorien. **Artikel hinzufügen** öffnet eine
  Auswahl der Shop-Artikel, die noch nicht in der Kategorie sind; **Entfernen** nimmt die
  angehakten Zeilen heraus.
- In der Artikelliste stehen unter *Aktionen* **Zu Shop-Kategorie hinzufügen** und **Aus
  Shop-Kategorie entfernen**. Sie fragen nach einer Kategorie und ändern alle angehakten Artikel.

Beides speichert die Artikel sofort, mit Eintrag im Verlauf. Ein Artikel, den der Benutzer nicht
bearbeiten darf, bleibt, wie er ist; die Meldung nennt ihn. Die Knöpfe sieht nur, wer Artikel
bearbeiten darf.

**Den Baum pflegen:** Ist in den **Shopware-Einstellungen** unter *ERPNext pflegt* der
*Kategoriebaum* angehakt, bringt jede Übertragung aller Artikel zuerst die Kategorien des Shops auf
den Stand von ERPNext, vor den Produkten. **Jetzt an Shop übertragen** an einem Artikel tut das
nicht. Gesendet wird nur, was abweicht:

| Angabe im Shop | Quelle in ERPNext |
| --- | --- |
| Name | *Kategoriename* |
| Beschreibung, Meta-Titel, Meta-Beschreibung, Schlüsselwörter | die gleichnamigen Felder im Abschnitt *Texte und SEO* |
| Übergeordnete Kategorie | *Übergeordnete Kategorie*; ohne sie ist die Kategorie im Shop eine oberste |
| Reihenfolge unter den Geschwistern | *Position*, kleinere zuerst, bei gleicher Position nach Name |
| Aktiv | *Aktiv* |
| In der Navigation sichtbar | *In Navigation anzeigen* |

Die Texte gehen in jeder Sprache an den Shop, wie beim Artikel. Was jemand im Shop an diesen
Angaben ändert, stellt die nächste Übertragung wieder auf den Stand von ERPNext.

Die *Beschreibung* ist die Ausnahme: Der Shop schreibt HTML beim Speichern um, deshalb lässt sie
sich nicht Lauf für Lauf vergleichen. Sie wird gesendet, wenn sie sich in ERPNext seit der letzten
Übertragung geändert hat. Eine Beschreibung, die im Shop geändert wurde, bleibt dort stehen, bis
sie in ERPNext geändert wird.

Eine Kategorie ohne
*Shopware-Kategorie-ID* wird im Shop als normale Seite angelegt, ihre übergeordnete vor ihr, und
die ID wird gespeichert.

**Was ERPNext nicht anfasst:**

- Eine Kategorie, die nur der Shop hat, bleibt, wie sie ist. Nur ihr Platz ändert sich: Unter
  einer übergeordneten Kategorie stehen zuerst die Kategorien aus ERPNext, danach die übrigen des
  Shops in ihrer bisherigen Reihenfolge.
- Art der Kategorie, Layout, Bilder, Links, Produktstreams, Zusatzfelder und die
  SEO-Einstellungen der Adresse pflegt der Shop.
- Im Shop wird **keine Kategorie gelöscht**.

**Umbenennen und Verschieben:** Name und übergeordnete Kategorie sind Teil der Adresse einer
Kategorie im Shop. Wird an einer Kategorie mit *Shopware-Kategorie-ID* der *Kategoriename*, die
*Übergeordnete Kategorie* oder die Übersetzung des Namens geändert, weist ERPNext darauf hin: Mit
der nächsten Übertragung ändert sich die Adresse dieser Kategorie und ihrer Unterkategorien. Die
alte Adresse leitet auf die neue weiter. Nach dem Verschieben überträgt ERPNext die Artikel der
Kategorie und ihrer Unterkategorien noch einmal, damit der Shop ihren Kategoriepfad neu berechnet.

**Eine Kategorie übernehmen, die der Shop schon hat:** an der **Shop-Kategorie** ihre ID aus dem
Shop in *Shopware-Kategorie-ID* eintragen. Die ID hat 32 Zeichen aus 0-9 und a-f und darf an
keiner anderen Kategorie stehen. Ist der *Kategoriebaum* angehakt, liest ERPNext beim Speichern die Kategorie aus dem Shop und
übernimmt ihre Texte in jeder Sprache dorthin, wo die Shop-Kategorie noch keinen hat. Kennt der
Shop die ID nicht oder ist er nicht erreichbar, wird nicht gespeichert. Ist die ID gespeichert,
lässt sie sich nicht mehr ändern. Name, übergeordnete Kategorie und die übrigen Angaben kommen ab
der nächsten Übertragung aus ERPNext.

Zwei Kategorien mit derselben übergeordneten Kategorie dürfen nicht gleich heißen.

**Löschen:** Wird eine **Shop-Kategorie** mit *Shopware-Kategorie-ID* gelöscht, während der
*Kategoriebaum* angehakt ist, schaltet ERPNext sie im Shop sofort aus, auch wenn *Produkte
automatisch übertragen* nicht angehakt ist. Gelöscht wird sie dort nicht. Erreicht ERPNext den
Shop nicht, bleibt die Kategorie in ERPNext, und die Meldung nennt den Grund. **Trotzdem löschen**
löscht sie dann nur in ERPNext; im Shop bleibt sie, wie sie ist. Ohne den Haken fragt ERPNext den
Shop beim Löschen nicht.

**Fehler:** Lehnt der Shop eine Kategorie ab, steht der Grund an ihr in
*Fehler bei Übertragung an Shop*. Die anderen Kategorien und die Artikel werden trotzdem
übertragen; nur die Unterkategorien einer abgelehnten neuen Kategorie scheitern mit ihr. Die Kategorie wird bei jedem Lauf erneut versucht; ist die Ursache behoben,
verschwindet die Meldung.

## Eigenschaften

Eigenschaften sind die Filter in den Listen des Shops. In ERPNext ist jede Gruppe ein
**Artikelattribut**, ihre Werte stehen in dessen Tabelle.

**Einem Artikel zuordnen:** im Reiter **Shopware**, Abschnitt *Eigenschaften*, in der Tabelle
*Shop-Eigenschaften* je Zeile ein *Attribut* und einen *Attributwert* wählen. Ein Artikel kann
mehrere Werte desselben Attributs tragen. Derselbe Wert zweimal wird abgelehnt.

**Neuen Wert oder neue Gruppe anlegen:** das **Artikelattribut** öffnen und den Wert in die
Tabelle eintragen, oder ein neues Artikelattribut anlegen. ERPNext verlangt zu jedem Wert eine
Abkürzung. Der Shop bekommt eine Gruppe, sobald ein Shop-Artikel sie verwendet, und dann mit
allen ihren Werten.

**Andere Sprachen:** Am gespeicherten Artikelattribut steht neben *Attributname* eine Weltkugel
wie am Artikel, siehe [Texte in anderen Sprachen](#texte-in-anderen-sprachen). Eine zweite steht
neben der Tabelle *Artikel-Attributwerte*. Dahinter stehen die Kürzel der Sprachen, in denen
jeder Wert eine Übersetzung hat. Ein Klick öffnet eine Tabelle: eine Zeile je Wert, eine Spalte
je Sprache aus den *Unterstützten Sprachen* der **Shopware-Einstellungen**, ohne die
Standardsprache. Übersetzung eintragen und speichern; ein geleertes Feld löscht die Übersetzung.
Ohne Übersetzung zeigt der Shop den Text der Standardsprache.

**Umbenennen und Entfernen:**

- Ein umbenannter Wert wird an allen Artikeln mit umbenannt und heißt nach der nächsten
  Übertragung auch im Shop so. Seine Übersetzungen bleiben.
- Ein Wert, den noch ein Artikel trägt, lässt sich nicht entfernen. Erst die Zeilen an den
  Artikeln löschen.
- Im Shop löscht ERPNext keine Gruppe und keinen Wert. Ein Wert, den kein Produkt mehr trägt,
  erscheint dort in keinem Filter.

Darstellung, Sortierung und ob eine Gruppe als Filter erscheint, bleiben Einstellungen im Shop.
Numerische Artikelattribute überträgt ERPNext nicht.

## Varianten

Ein Produkt mit Varianten besteht in ERPNext aus einer **Vorlage** (Artikel mit
*Hat Varianten*) und einem eigenen Artikel je Variante, der im Feld *Variante von* auf die
Vorlage zeigt. Im Shop ist die Vorlage das Hauptprodukt, auf dessen Seite der Kunde die Variante
wählt. Bestellt, geliefert und gelagert wird immer die Variante, nie die Vorlage.

**Neue Variante anlegen:**

1. Die Vorlage öffnen, **Erstellen → Einzelvariante**, den Attributwert wählen und speichern.
   Gibt es den Wert noch nicht, ihn zuerst am **Artikelattribut** eintragen.
2. An der Variante *Ist Shopware-Artikel* anhaken und die Angaben im Reiter **Shopware**
   prüfen. ERPNext kopiert sie beim Anlegen nicht von der Vorlage.
3. Einen Artikelpreis in der *Preisliste* der **Shopware-Einstellungen** anlegen.

Für ein neues Produkt mit Varianten zuerst die Vorlage anlegen: *Hat Varianten* anhaken und in
der Tabelle *Attribute* das Artikelattribut eintragen, dann die Varianten wie oben.

**Was gilt:**

- Jede Variante wird vollständig übertragen, mit eigenem Namen, Preis, Kategorien und Texten.
  Bleibt ein Text an der Variante leer, zeigt der Shop den des Hauptprodukts. Das gilt auch je
  Sprache: ohne Übersetzung an der Variante erscheint die des Hauptprodukts.
- Der Kunde kann die Attributwerte aller Varianten wählen, die Shop-Artikel sind. Wird
  *Ist Shopware-Artikel* an einer Variante abgewählt, wird sie im Shop inaktiv und ihr Wert
  verschwindet aus der Auswahl.
- Der Attributwert einer Variante ist im Shop zugleich ihre Eigenschaft, damit die Filter sie
  finden. Er muss nicht in den *Shop-Eigenschaften* stehen. Ist *Eigenschaften* unter
  *ERPNext pflegt* nicht angehakt, überträgt ERPNext nur die Option der Variante und keine
  Eigenschaften.
- **Preis der Vorlage:** ERPNext lässt an einer Vorlage keinen Artikelpreis zu. Das Hauptprodukt
  bekommt den niedrigsten Preis der Varianten, die Shop-Artikel sind.
- Die Vorlage wird vor ihren Varianten übertragen. Solange der Shop die Vorlage nicht annimmt,
  warten ihre Varianten mit einer Meldung.
- **Jetzt an Shop übertragen** an einer Variante überträgt auch ihre Vorlage, damit die Auswahl
  am Hauptprodukt stimmt.
- Eine Vorlage hat keinen Bestand; übertragen wird der Bestand der Varianten.

**Vorsicht beim Speichern einer Vorlage:** ERPNext kopiert dabei die Felder aus den
**Einstellungen zur Artikelvariante** auf alle ihre Varianten, etwa Artikelgruppe, Steuern,
Standardwerte, *Lager verwalten* und *Verkauf erlauben*. Abweichende Werte an den Varianten gehen
verloren. Die Angaben im Reiter **Shopware** stehen nicht in dieser Liste und bleiben. Wer
das Kopieren nicht will, hakt dort *Aktualisieren Sie keine Varianten beim Speichern* an.

Wie ein Produkt mit Varianten in den Listen des Shops erscheint (ein Eintrag für das
Hauptprodukt, welche Variante zuerst gezeigt wird), bleibt eine Einstellung im Shop.

## Cross-Selling

Cross-Selling sind die Produktlisten auf der Produktseite im Shop. Jede Liste gehört zu einer
**Shopware-Cross-Selling-Gruppe**: Ihr *Gruppenname* ist die Überschrift der Liste, ihre
*Position* der Platz auf der Produktseite, kleinere zuerst.

**Einem Artikel zuordnen:** im Reiter **Shopware**, Abschnitt *Cross-Selling*, in der Tabelle
*Shop-Cross-Selling* je Zeile eine *Cross-Selling-Gruppe* und einen *Artikel* wählen. Die
Reihenfolge der Zeilen ist die Reihenfolge in der Liste im Shop. Derselbe Artikel darf in
mehreren Gruppen stehen. Steht er in einer Gruppe ein zweites Mal oder führt eine Zeile den
Artikel selbst auf, entfernt ERPNext diese Zeile beim Speichern und zeigt einen Hinweis; die
erste Zeile bleibt.

**Gegenseitig:** Ist an der Gruppe *Gegenseitig* angehakt, ergänzt ERPNext beim Speichern die
Gegenrichtung: Wird an Artikel 1 der Artikel 2 eingetragen, bekommt Artikel 2 in derselben Gruppe
eine Zeile mit Artikel 1. Wird die Zeile an Artikel 1 gelöscht, verschwindet auch die an Artikel 2.
Die Änderung steht im Verlauf von Artikel 2; ist Artikel 2 gerade in einem anderen Fenster offen,
muss er dort neu geladen werden, bevor er gespeichert werden kann. *Gegenseitig* nachträglich
anzuhaken ergänzt an vorhandenen Zeilen nichts.

**Im Shop:**

- Je Gruppe, in der der Artikel Zeilen hat, eine Liste mit den aufgeführten Artikeln.
- Ein aufgeführter Artikel, der noch nicht im Shop ist (ohne *Shopware-Produkt-ID*), fehlt in der
  Liste. Ist er übertragen, kommt er mit der nächsten Übertragung dazu.
- Eine Variante ohne eigene Zeilen zeigt im Shop die Listen ihres Hauptprodukts. Hat sie eigene
  Zeilen, bekommt sie die Zeilen der Vorlage und danach ihre eigenen. Eine Zeile der Vorlage, die
  die Variante selbst aufführt, fehlt in deren Liste.
- Eine geänderte Gruppe (Name, Position, Übersetzung) geht mit der nächsten Übertragung an alle
  Artikel, die sie verwenden.
- Dynamische Listen (Produktstreams) pflegt der Shop. ERPNext fasst sie nicht an.

## Bilder

**Einem Artikel zuordnen:** im Reiter **Shopware**, Abschnitt *Bilder*, in der Tabelle
*Shop-Bilder* je Zeile ein *Bild*: eine hochgeladene Datei oder die Adresse eines Bildes im Web,
beginnend mit `https://` oder `http://`. Zeile 1 ist das Hauptbild des Artikels und im Shop das
Titelbild, die Reihenfolge der Zeilen ist die Reihenfolge im Shop. Steht dasselbe Bild zweimal in
der Tabelle, entfernt ERPNext die zweite Zeile beim Speichern und zeigt einen Hinweis.

**Alt-Text und Titel:** *Alt-Text* und *Titel* der Zeile gehen an das Bild im Shop, je bis zu
255 Zeichen. Bleibt eines leer, zeigt der Shop an seiner Stelle den Namen des Produkts in der
Sprache des Besuchers. Für die Übersetzungen steht am gespeicherten Artikel eine Weltkugel neben
*Shop-Bilder*. Dahinter stehen die Kürzel der Sprachen, in denen jeder ausgefüllte *Alt-Text*
und *Titel* eine Übersetzung hat. Ein Klick öffnet eine Tabelle: eine Zeile je Bild und Feld,
benannt nach Zeilennummer, Dateiname und Feld, eine Spalte je Sprache. Ein neues Bild erscheint
dort, sobald der Artikel gespeichert ist.

**Im Shop:**

- Jeder Artikel hat im Shop seine eigenen Bilder. Verwenden mehrere Artikel dieselbe Datei, liegt
  sie im Shop einmal je Artikel.
- Eine Datei, öffentlich oder privat, lädt ERPNext beim Übertragen in den Shop hoch, in den Ordner
  für Produktbilder. Eine private Datei kann nur in die Tabelle setzen, wer sie selbst öffnen darf:
  Im Shop sieht sie jeder.
- Hat das Produkt im Shop schon ein Bild mit demselben Inhalt, bleibt dessen Datei, wie sie ist,
  und wird nicht noch einmal hochgeladen. Zeigt auch ein anderes Produkt dieses Bild, bekommt der
  Artikel im Shop ein eigenes, und das gemeinsame bleibt unverändert.
- Im Shop heißt die Datei wie in ERPNext. Zeichen, die der Shop in Dateinamen nicht erlaubt,
  werden zu einem Bindestrich. Ist der Name dort schon vergeben, hängt der Shop eine Nummer an.
- Eine Adresse im Web verknüpft der Shop nur: Er speichert keine Datei und erzeugt keine
  Vorschaubilder, die Besucher laden das Bild von dieser Adresse. Die Adresse muss auf eine
  Dateiendung wie `.jpg` oder `.png` enden. Das kann der Shop ab Shopware 6.6.10.
- Ein Bild, das nicht mehr in der Tabelle steht, wird vom Produkt entfernt und im Shop gelöscht,
  außer ein anderes Produkt verwendet es.
- Eine Variante mit eigenen Zeilen zeigt nur ihre eigenen Bilder. Eine Variante ohne Zeilen zeigt
  die Bilder ihres Hauptprodukts.
- *Shop-Bilder* wird weder beim Duplizieren eines Artikels noch von einer Vorlage auf ihre
  Varianten kopiert.
- Lehnt der Shop ein Bild ab, wird der Artikel nicht übertragen, und der Grund steht in
  *Fehler bei Übertragung an Shop*. Die anderen Artikel werden trotzdem übertragen.

## Bestand

Den Bestand pflegt niemand am Artikel. ERPNext rechnet etwa alle 15 Minuten (Voreinstellung) aus den Lagerbuchungen,
wie viel der Shop verkaufen kann, und überträgt die Zahl, wenn sie sich geändert hat. Unmittelbar
davor werden die Bestellungen importiert, damit jede Bestellung mitzählt, die der Shop schon
abgezogen hat.

| Was | Wirkung auf die Zahl im Shop |
| --- | --- |
| Bestand in den *Shop-Lagern* der **Shopware-Einstellungen** und in allen Lagern darunter | zählt |
| Bestand in anderen Lagern | zählt nicht |
| Menge in gebuchten Aufträgen, die noch nicht geliefert ist | wird abgezogen |
| Menge in Shop-Bestellungen mit Status „Neu“ oder „Auftrag erstellt“ | wird abgezogen |

- Der Shop bekommt eine ganze Zahl, nie weniger als 0.
- Verkauft der Shop den Artikel als Packung, bekommt er die Zahl ganzer Packungen: 35 Stück bei
  10 Stück je Packung sind 3.
- Der Shop zieht eine Bestellung sofort selbst ab. ERPNext zieht sie ab, sobald sie importiert
  ist, und danach über den Auftrag. Sie zählt also durchgehend genau einmal.
- Eine Bestellung, die noch auf die Zahlung beim Zahlungsanbieter wartet, importiert ERPNext
  nicht. Ändert sich in dieser Zeit der Bestand des Artikels, gibt die Übertragung ihre Menge
  bis zum Import wieder frei.
- Eine abgelehnte Bestellung gibt ihre Menge wieder frei, ebenso ein Auftrag mit Status
  „Angehalten“ oder „Geschlossen“. Auch der Shop gibt die Menge frei, wenn die Bestellung dort
  storniert wird; siehe [Ablehnen](shopware-bestellungen.md#ablehnen).
- Übertragen wird nur für Lagerartikel, die mit einem Produkt im Shop verknüpft sind und genau
  einen gültigen Preis haben. Vorlagen haben keinen Bestand und werden ausgelassen.

Lehnt der Shop den Bestand eines Artikels ab, steht der Grund am Artikel im Feld
*Fehler bei Bestandsübertragung an Shop*. Der Artikel wird bei jedem Lauf erneut versucht.

## Was nicht übertragen wird

Diese Angaben fasst ERPNext im Shop nicht an. Sie werden bis auf Weiteres im Shop gepflegt:

- Suchbegriffe
- Dynamische Cross-Selling-Listen (Produktstreams)
- Herstellernummer, Erscheinungsdatum

## Was der Shop dabei verliert

Für jedes übertragene Produkt räumt ERPNext auf, damit der Shop genau das zeigt, was am Artikel
steht. Kategorien, Eigenschaften, Cross-Selling-Listen und Bilder räumt es nur auf, wenn der Teil
unter *ERPNext pflegt* angehakt ist:

- **Kategorien**, die am Artikel nicht mehr stehen, werden im Shop entfernt.
- **Eigenschaften**, die am Artikel nicht in *Shop-Eigenschaften* stehen, werden am Produkt
  entfernt. Bei einer Variante bleibt ihr Attributwert.
- **Wählbare Werte** am Hauptprodukt, zu denen es keine Variante mehr gibt, die Shop-Artikel ist,
  werden entfernt, ebenso Optionen an einer Variante, die nicht ihre Attributwerte sind.
- **Preise je Kundengruppe** am Produkt (im Shop „Erweiterte Preise“) werden gelöscht. Es gibt
  einen Preis je Produkt, den aus ERPNext. Rabatte für Kundengruppen lassen sich über die
  Rabattaktionen des Shops geben.
- **Manuelle Cross-Selling-Listen**, die nicht aus ERPNext kommen, werden gelöscht, ebenso
  Produkte in einer Liste aus ERPNext, die am Artikel nicht mehr stehen. Die Listen, die
  **Vorhandene Produkte verknüpfen** übernommen hat, ersetzt die erste Übertragung durch Listen
  aus ERPNext. Eine Variante mit eigenen Listen im Shop zeigt danach die Zeilen ihrer Vorlage vor
  ihren eigenen.
- **Bilder**, die nicht in *Shop-Bilder* stehen, werden vom Produkt entfernt und im Shop
  gelöscht, außer ein anderes Produkt verwendet sie. Ein Artikel ohne Zeilen verliert damit alle
  Bilder seines Produkts; **Vorhandene Produkte verknüpfen** übernimmt sie vorher aus dem Shop.
- **Sichtbarkeit in anderen Verkaufskanälen** wird entfernt. Das Produkt ist im Verkaufskanal
  der **Shopware-Einstellungen** sichtbar.

## Wenn ein Artikel nicht ankommt

Kann ERPNext einen Artikel nicht übertragen, steht der Grund im Feld
*Fehler bei Übertragung an Shop*. Alle anderen Artikel werden trotzdem übertragen. Der Artikel
wird bei jedem Lauf erneut versucht; ist die Ursache behoben, verschwindet die Meldung von selbst.

| Meldung | Was zu tun ist |
| --- | --- |
| Kein Preis in Preisliste … | Artikelpreis in der *Preisliste* der **Shopware-Einstellungen** anlegen. Ein Preis von 0 zählt als kein Preis, ebenso ein Preis, der noch nicht oder nicht mehr gültig ist. |
| Preise in mehr als einer Einheit in Preisliste … | Der Artikel hat gültige Preise in verschiedenen Einheiten. Einen davon beenden oder löschen, damit eindeutig ist, was der Shop verkauft. |
| Eine Meldung, die die Tabelle *Steuern* nennt | Keine Artikelsteuervorlage des Artikels oder seiner Artikelgruppen steht in der Tabelle *Steuern* der **Shopware-Einstellungen**, und es gibt dort keine Zeile ohne Vorlage. Artikelsteuer am Artikel oder an der Artikelgruppe eintragen oder an den Systemverwalter wenden, siehe [Steuersätze im Shop](shopware-einrichtung.md#steuersatze-im-shop). |
| Der Shop hat keinen Steuersatz von … % | Den Steuersatz gibt es im Shop nicht. An den Systemverwalter wenden. |
| Der Shop hat keine Lieferzeit … | Die **Shopware-Lieferzeit** im *Lieferstatus* gibt es im Shop nicht. Eine andere wählen oder das Feld leeren. Eine Lieferzeit, die im Shop neu angelegt wurde, übernimmt **Vorhandene Produkte verknüpfen**. |
| Shop-Kategorie … hat keine Shopware-ID | Die Kategorie ist im Shop noch nicht angelegt oder nicht zugeordnet. Ist der *Kategoriebaum* angehakt, legt die nächste Übertragung aller Artikel sie an; sonst an den Systemverwalter wenden. |
| Keine Variante, die Shop-Artikel ist, hat einen Preis in Preisliste … | Meldung an einer Vorlage: Ihr Preis kommt von den Varianten. An mindestens einer Variante *Ist Shopware-Artikel* anhaken und einen Artikelpreis anlegen. |
| Der Shop hat die Produktnummer … bereits unter einer anderen ID … | Das Produkt gibt es im Shop schon, es ist aber nicht verknüpft. **Vorhandene Produkte verknüpfen** in den **Shopware-Einstellungen** ausführen lassen. |
| Die Vorlage … ist kein Shop-Artikel | Eine Variante braucht ihr Hauptprodukt im Shop. An der Vorlage *Ist Shopware-Artikel* anhaken. |
| Die Vorlage … ist noch nicht im Shop | Die Vorlage selbst konnte nicht übertragen werden. Die Meldung an der Vorlage beheben; die Varianten folgen von selbst. |
| Im Shop ist das Produkt … in ERPNext … | Hauptprodukt und Varianten sind im Shop anders aufgebaut als Vorlage und Varianten in ERPNext. ERPNext ändert daran nichts. An den Systemverwalter wenden; für Varianten, die es im Shop schon gab, hilft **Vorhandene Produkte verknüpfen**. |
| Die Variante hat keine Attribute / Artikelattribut … ist numerisch | Der Shop kennt nur Varianten mit Attributwerten aus einer Liste. Varianten nach Hersteller oder mit numerischem Attribut überträgt ERPNext nicht. |
| Shop-Bilder, Zeile …: … ist weder eine Datei dieses Systems noch eine Webadresse | Das Bild in dieser Zeile neu hochladen oder eine Adresse eintragen, die mit `https://` beginnt. |
| Shop-Bilder, Zeile …: Der Dateityp von … ist an der Adresse nicht zu erkennen | Eine Adresse verwenden, die auf eine Bildendung wie `.jpg` oder `.png` endet, oder das Bild als Datei hochladen. |
| Artikelattribut … konnte nicht an den Shop übertragen werden | Der Shop hat eine Gruppe oder einen ihrer Werte abgelehnt. Bis das behoben ist, überträgt ERPNext keine Artikel. An den Systemverwalter wenden. |
| Eine Meldung, die mit „HTTP“ beginnt | Der Shop hat die Übertragung abgelehnt. Die Meldung nennt das Feld. Hilft das nicht weiter, an den Systemverwalter wenden: **Shop-Protokoll** am Artikel zeigt ihm, was gesendet wurde und was der Shop geantwortet hat. |

**Jetzt an Shop übertragen** zeigt dieselbe Meldung sofort an.
