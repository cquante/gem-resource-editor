# GEM-RSC-Editor

[English](README.md) · **Deutsch**

[![Tests](https://github.com/cquante/gem-resource-editor/actions/workflows/tests.yml/badge.svg)](https://github.com/cquante/gem-resource-editor/actions/workflows/tests.yml)

Ein Editor für GEM-Resource-Dateien (`*.RSC`) von Atari ST, TT und Falcon. Er baut auf dem
[GEM-RSC-Anzeiger](https://github.com/cquante/gem-resource-viewer) auf und zeichnet Dialoge, Menüs, Alerts, Icons
und Mauszeiger so, wie das AES von EmuTOS sie auf den Bildschirm bringt.

![Pixeleditor mit einem Icon aus EmuTOS](docs/pixels.png)

![Alert-Editor mit mitlaufender Vorschau](docs/alert.png)

![Dialog-Editor](docs/dialog.png)

## Stand

| Kategorie | Ansehen | Bearbeiten |
|---|---|---|
| Icons, Farb-Icons, Bitmaps, Mauszeiger | ja | ja |
| Strings, Alerts, TEDINFOs | ja | ja |
| Menüs, Dialoge | ja | Lage, Größe, Flags, Status, Farben, Texte |

Dialoge, Menüs, Alerts, Strings und Bilder lassen sich anlegen, duplizieren und löschen, ebenso die Objekte in
Dialogen und Menüs. Auch ganz neue Dateien sind möglich. Namen lassen sich vergeben und Konstanten für C,
Pascal, GFA-Basic und Assembler schreiben.

Unterstützt werden das Atari-Format (Big-Endian), PC-GEM (Little-Endian), das große Format mit 32-Bit-Offsets und
die Farb-Icon-Erweiterung. Namensdateien (`.HRD`, `.DEF`, `.RSD`, `.DFN`, `.RSO`) neben der RSC werden gelesen
und geschrieben, `.RSM` nur gelesen.

## Voraussetzungen und Start

Python 3.10 oder neuer (entwickelt und getestet mit 3.14) und PyQt6, sonst nichts.

```
sudo apt install python3-pyqt6        # Debian, Ubuntu, Kubuntu
pip install -r requirements.txt       # oder mit pip
python3 src/editor.py DATEI.RSC
```

```
./install.sh                 Startbefehl, Startmenü (Entwicklung), Doppelklick auf .rsc-Dateien
./install.sh --set-default   auch dann Standard für .rsc werden, wenn schon ein anderes Programm eingetragen ist
./install.sh --uninstall     alles wieder entfernen
```

Das Skript braucht keine Root-Rechte und kopiert nichts; alles verweist auf dieses Verzeichnis.

Die Oberfläche gibt es auf Deutsch und Englisch. Sie folgt der Systemsprache; `--lang de`, `--lang en` oder die
Umgebungsvariable `GEM_RSC_LANG` legen sie fest.

## Bedienung

Links steht der Baum: die Datei, darunter die Kategorien, darunter die Elemente. Ein Klick auf die Datei
oder eine Kategorie zeigt die Übersicht, ein Klick auf ein Element öffnet es in einem Reiter. Ein Reiter ist
zunächst vorläufig, der nächste Klick ersetzt ihn; Doppelklick oder eine Änderung behält ihn.

**Änderungen liegen im Knoten, nicht im Editor.** Ein Reiter lässt sich jederzeit schließen, ohne dass etwas
verloren geht, auch der Rückgängig-Verlauf bleibt. Geänderte Knoten tragen den Punkt ●. In die Datei kommen die
Änderungen mit „Speichern“.

In einem geöffneten Element betrifft „Rückgängig“ (Strg+Z) nur dieses. In der Übersicht nimmt es die letzte Änderung in der ganzen
Datei zurück und öffnet das betroffene Element; noch einmal gedrückt, geht es mit der Änderung davor weiter, bis etwas anderes
geschieht. Auch neue und gelöschte Elemente zählen dazu, und was mehrere Elemente auf einmal geändert hat, etwa das Ersetzen aller
Treffer, ist ein Schritt. „Datei → Neu laden“ (Strg+R) liest die Datei wieder von der Platte, bei ungespeicherten Änderungen erst
nach einer Rückfrage.

### Neue Dateien und Elemente

„Datei → Neu …“ beginnt eine leere Resource. Neue Elemente entstehen über „Bearbeiten → Neues Element“, den Knopf in der
Übersicht einer Kategorie oder das Kontextmenü im Baum; dort lässt sich auch duplizieren und löschen (Entf).

Für Dialoge gibt es Vorlagen: Meldung mit OK und Abbruch, Eingabefelder, Auswahl mit Radioknöpfen, Liste mit Rollbalken,
Fortschrittsanzeige und „Über das Programm“. Sie bestehen nur aus Objekttypen des ursprünglichen AES und funktionieren
daher unter jedem TOS.

Löschen merkt den Knoten nur vor: Er ist durchgestrichen und lässt sich bis zum Speichern wiederherstellen. Bilder, die
noch ein Objekt zeigt, lassen sich nicht löschen. TEDINFOs kommen und gehen mit ihren Objekten. Was auf einen gelöschten
Baum, String oder ein gelöschtes Bild folgt, rückt eine Nummer auf; Namen in Namensdateien wandern mit, wie unter
„Dialoge und Menüs“ beschrieben.

### Bilder

| Taste | Werkzeug | Taste | Befehl |
|---|---|---|---|
| B | Stift | X | Farben vertauschen |
| E | Radierer | H, V | spiegeln |
| L | Linie | T | 90° drehen |
| R, Umschalt+R | Rechteck, gefüllt | G | Raster |
| O, Umschalt+O | Ellipse, gefüllt | +, −, 0 | Zoom, einpassen |
| F | Füllen | Strg+Mausrad | Zoom |
| I | Pipette | mittlere Maustaste | Ausschnitt verschieben |
| D, Umschalt+D | Verlauf, linear oder radial | | |
| S | Auswahl | Pfeiltasten | Auswahl oder ganzes Bild verschieben |

Die linke Maustaste malt mit der ersten, die rechte mit der zweiten Farbe (anfangs „durchsichtig“).

Verläufe gehen von der ersten zur zweiten Farbe, vom Anfang bis zum Ende der gezogenen Strecke. Sie füllen die
Auswahl oder ohne Auswahl die zusammenhängende Fläche unter dem Startpunkt. Zwischentöne kommen aus der Palette und
werden gerastert; der Knopf neben dem Auswahlwerkzeug schaltet das ab.

„Größe ändern …“ passt auf Wunsch die Objekte an, die das Bild zeigen, um so viele Pixel, wie das Bild wächst oder
schrumpft. „Größe an das Bild anpassen“ im Kontextmenü eines Dialogs gibt den gewählten Objekten genau die Größe ihres
Bildes.

### Kopieren und Einfügen

Strg+C im Baum oder in der Übersicht kopiert Elemente mit allen Eigenschaften, Strg+V fügt sie als neue Elemente ein, auch
in einem anderen Fenster des Editors: alle Farbstufen, Masken, eigene Bilder für „gewählt“, Text, Zeichen, Farben und
Positionen. In der Übersicht lassen sich mehrere Elemente auswählen, eine Kategorie im Baum steht für alle ihre Elemente.
Dialoge und Menüs bringen ihre TEDINFOs und Bilder mit; Bilder, die es in der Zieldatei genau so schon gibt, werden dort
mitbenutzt. Namen kommen mit, wenn sie in der Zieldatei noch frei sind.

„Durch Zwischenablage ersetzen“ gibt einem vorhandenen Bild, String oder Alert den kopierten Inhalt. Nummer und Name
bleiben, ebenso die Objekte, die das Bild zeigen.

Umschalt+Strg+C und Umschalt+Strg+V tun dasselbe von überall her, auch bei geöffnetem Reiter. Im Pixel-Editor kopiert
Strg+C die Auswahl oder ohne Auswahl das ganze Element; Strg+V fügt dort Bildpunkte ein, bei gleicher Farbanzahl mit
unveränderten Farbnummern. Andere Programme bekommen ein Bild oder Text. Umgekehrt führt ein Bild aus einem anderen
Programm, bei gewählter Bildkategorie eingefügt, in denselben Dialog wie beim Ziehen.

Objekte in Dialogen lassen sich ebenso kopieren (Strg+C), ausschneiden (Strg+X) und einfügen (Strg+V), mit ihrem ganzen
Inhalt, auch mehrere zugleich und in einen Dialog einer anderen Datei. Sie kommen in den gewählten Kasten, sonst neben
das gewählte Objekt. In Menüs gilt das für Einträge und, bei gewähltem Titel, für ganze Menüs außer dem ersten; die
Menüs rechts davon rücken weiter. Kopierte Icons und Bitmaps werden in einem Dialog zu Objekten, die sie zeigen.

### Bilder aus anderen Programmen

Ein Bild aus der Dateiverwaltung oder dem Webbrowser, auf „Icons“, „Farb-Icons“ oder „Bitmaps“ im Baum oder in die
Übersicht einer solchen Kategorie gezogen, wird dort ein neues Element. In einen Pixel-Editor gezogen, wird es dort
eingefügt. Vorher zeigt ein Dialog das Ergebnis; Größe, Anpassung, Rasterung, Helligkeit und Kontrast sind einstellbar,
der Hintergrund lässt sich durchsichtig machen, und für Farb-Icons sind die Farbstufen wählbar. „Abbrechen“ ändert
nichts. Mehrere Bilder kommen nacheinander an die Reihe oder werden alle wie das erste umgewandelt.

Neue Elemente beginnen in der Form des Bildes; größere Bilder werden als Icon etwa 32 Pixel lang. Das Schloss neben Breite
und Höhe hält beide zusammen: Ändert sich eine, folgt die andere, und das Bild wird mitskaliert. Weil die Breite ein Vielfaches von
16 sein muss, richtet sich die Höhe nach ihr. Farb-Icons beginnen mit 256 Farben, wenn das Bild damit sichtbar besser getroffen wird
als mit 16; auf Bildschirmen mit 16 Farben zeigt das AES dann aber das einfarbige Bild. „16 und 256 Farben“ passt für beide.

Icons und Bitmaps sind in GEM immer einfarbig; Farbe gibt es nur in Farb-Icons. Bei farbigen Bildern weist der Dialog
darauf hin und bietet an, stattdessen ein Farb-Icon anzulegen.

Auf einen Dialog gezogen, wird das Bild je nach Wahl eine neue Bitmap, ein Icon oder ein Farb-Icon und gleich ein Objekt,
das es zeigt, und zwar in dem Kasten unter der Maus. Für farbige Bilder ist Farb-Icon voreingestellt. Rückgängig im Dialog entfernt das Objekt; das Bild bleibt im Baum
und lässt sich dort löschen.

„Mehrfarbig aus Bitmaps“ macht aus einem farbigen Bild zwei bis vier einfarbige Bitmaps übereinander, bei weißen Stellen
eine weitere für Weiß. Anders als ein Farb-Icon braucht das kein neueres AES. Die passenden Farben sucht der Editor unter den
16 GEM-Farben aus; für ST-Mittel lassen sie sich auf Schwarz, Rot und Grün beschränken. Die Bitmaps liegen in einem
unsichtbaren Kasten und werden mit ihm verschoben und kopiert.

Aus dem Dateinamen wird ein Name für die Konstanten vorgeschlagen, etwa `OEL_KANNE` für „Öl-Kanne.png“; im Dialog lässt er
sich ändern oder löschen. Bitmaps und Mauszeiger tragen ihn selbst. Icons und Farb-Icons haben im RSC-Format keine eigene
Nummer für Programme, deshalb bekommt ihn das erste Objekt, das sie zeigt. Bis dahin merkt sich der Editor den Namen, aber
nur, solange die Datei geöffnet ist.

Umgekehrt geht es auch: Ein Bild aus dem Baum oder der Übersicht, in einen Ordner der Dateiverwaltung gezogen, wird dort
als PNG-Datei gespeichert; eine ganze Kategorie exportiert alle ihre Bilder. In der Übersicht wählt Strg + Klick mehrere.
Dialoge, Menüs und Alerts werden so exportiert, wie sie auf dem Bildschirm aussehen, Farb-Icons in der farbigsten Stufe.
„Als PNG in einen Ordner exportieren …“ im Kontextmenü tut dasselbe ohne Ziehen. Ein Bild, das aus dem Baum auf einen
Dialog gezogen wird, bekommt dort ein Objekt, ohne dass eine Kopie entsteht.

Für Icons, Farb-Icons und Mauszeiger schlägt der Dialog auch eine Maske vor: eine geschlossene Fläche, die ringsum einen
Pixel größer ist als das Bild, sofern der Hintergrund durchsichtig oder einfarbig ist. Sie kann auch ohne Rand sein, genau
dem Bild entsprechen oder die ganze Fläche bedecken.

Im Pixel-Editor wird das Bild ein verschiebbarer Ausschnitt oder ersetzt das ganze Bild, bei Farb-Icons auch in allen
Farbstufen zugleich (eigene Bilder für „gewählt“ entfallen dabei). „Aus Bilddatei …“ im Kontextmenü einer Kategorie und
„Bild importieren …“ im Editor tun dasselbe ohne Ziehen. Es geht jedes Format, das Qt lesen kann, etwa PNG, JPEG, GIF,
BMP, SVG oder WebP, dazu die GEM-Bilder IMG und XIMG. „Als PNG oder IMG exportieren …“ im Pixel-Editor schreibt auch IMG-Dateien. Mauszeiger sind nur in Dateien ohne Bitmaps möglich, weil sie sonst nicht zu unterscheiden sind.

### Dialoge und Menüs

Ein Klick wählt ein Objekt, Ziehen verschiebt es, die Anfasser ändern die Größe. Die Pfeiltasten tun dasselbe (mit
Umschalt: Größe), Esc wählt das Elternobjekt. Positionen rasten auf Zeichen, halben Zeichen oder Pixeln ein. Rechts
stehen Typ, Text, Lage, Flags, Status, 3D-Art und das Aussehen von Kästen. Ein Doppelklick öffnet Bild oder TEDINFO
eines Objekts. Hinweise melden Objekte, die nicht anklickbar sind, einen Dialog, der sich nicht verlassen lässt,
oder Eingabefelder mit mehr als 80 Zeichen, für die ein einfaches AES keinen Platz hat.

Die Bits 12–15 der Flags und 8–15 des Status haben keinen allgemeinen Namen; Programme und Bibliotheken benutzen sie für
eigene Zwecke. Sie lassen sich einzeln über ihre Nummer setzen. Bei Objekten, die das Programm zeichnet (`G_USERDEF`),
stehen rechts `ub_code` und `ub_parm` des USERBLK. `ub_code` ist meist 0, bis das Programm seine Zeichenfunktion einträgt,
`ub_parm` ist eine Zahl, die diese Funktion bekommt.

`G_SHORTCUT` ist ein Text, dessen Tastenkürzel (wie in Menüs, zum Beispiel `^O`) am rechten Rand des Objekts steht. Gedacht
ist er für Menüs in Fenstern und Popups. MagiC und XaAES kennen diesen Typ; andere AES lassen den Platz leer. Das zeigt auch
„Ansicht → Erweiterte Objekte“, und ein Hinweis macht darauf aufmerksam. „Typ“ macht daraus einen `G_STRING` und umgekehrt.

„Typ“ macht auch aus Texten und Knöpfen formatierte mit TEDINFO und umgekehrt, ebenso aus Bitmaps, Icons und Farb-Icons die
jeweils anderen. Geht dabei etwas verloren, etwa Farben oder die Maske, meldet das der Editor. Er weist auch auf doppelt vergebene
Tasten hin, in Menüs und bei unterstrichenen Buchstaben in Dialogen.

Strg oder Umschalt + Klick wählt mehrere Objekte, ebenso ein Rahmen, der auf dem Hintergrund des Dialogs aufgezogen
wird; mit gedrückter Umschalttaste darf er auch in einem Kasten beginnen. Strg+A wählt alles im selben Kasten. Gewählte
Objekte werden gemeinsam verschoben, dupliziert und gelöscht, und Flags, Status und Farben gelten für alle. „Ausrichten“
richtet sie am zuletzt angeklickten Objekt aus (dicker Rahmen), gibt ihnen gleiche Breite oder Höhe oder verteilt sie
gleichmäßig. Außerdem rückt es das Gewählte in die Mitte des Kastens darum oder macht es so breit oder hoch wie diesen.
Die Nummern ändern sich dadurch nicht. In Menüs lassen sich mehrere Objekte verschieben und ausrichten,
aber nur einzeln anlegen und löschen.

Die Knöpfe über der Zeichnung (oder das Kontextmenü) fügen Objekte hinzu, duplizieren (Strg+D) und löschen (Entf) sie
und ändern ihre Reihenfolge (Strg+Hoch, Strg+Runter). In der Liste eines Dialogs lassen sie sich auch in einen anderen
Kasten ziehen; auf dem Bildschirm bleiben sie dabei an ihrem Platz. In Menüs kommen Einträge, Trennlinien und ganze
Menüs hinzu, Kästen und Positionen passen sich an. Das erste Menü gehört dem AES und behält seinen Aufbau.

„Sortieren“ ordnet die Objekte nach ihrer Lage, in Zeilen oder Spalten und von jeder Ecke aus: mehrere gewählte Objekte
untereinander oder alles im gewählten Kasten. Sie bekommen dabei auch neue Nummern in dieser Reihenfolge, denn Tab springt nach
der Nummer durch die Eingabefelder; „Nummern mitändern“ schaltet das ab. Auf dem Bildschirm ändert sich nichts, weil Objekte, die
sich überlappen, ihre Reihenfolge behalten. Vom Editor geschriebene Konstanten und Namensdateien ziehen beim Speichern mit, das
Programm muss aber neu übersetzt werden. „Von Hand“ ist für jede andere Reihenfolge: die Objekte nacheinander anklicken, jedes zeigt
seine Nummer; die Eingabetaste lässt den Rest dahinter stehen, Esc bricht ab.

„Kasten auflösen“ (Strg+Umschalt+G) löscht den gewählten Kasten, aber nicht seinen Inhalt: Der rückt in den Kasten darüber auf und
bleibt auf dem Bildschirm an seinem Platz. Nur Rahmen und Füllung des Kastens verschwinden, und die Nummern dahinter rücken nach.
Hatte der Kasten das Flag HIDETREE, bekommt es sein Inhalt. Radioknöpfe gehören zusammen, wenn sie im selben Kasten liegen; werden
dadurch zwei Gruppen zu einer, meldet das der Editor.

„Ausblenden“ (Strg+H, Knopf mit dem Auge) lässt die gewählten Objekte in der Zeichnung weg, um an die darunter zu kommen, etwa
in Dialogen mit mehreren Ebenen an derselben Stelle. In der Liste sind sie grau, in der Datei bleiben sie; Strg+Umschalt+H blendet
alle wieder ein. „Objekte mit HIDETREE zeigen“ zeichnet auch, was erst das Programm sichtbar macht, ohne das Flag zu ändern. Für den
Testmodus gilt beides nicht.

„Hinzufügen → Bausteine“ setzt mehrere zusammengehörige Objekte auf einmal unter den Inhalt des Dialogs, etwa OK und
Abbruch oder eine Liste mit Rollbalken; der Dialog wächst bei Bedarf. In Menüs setzt „Tastenkürzel ausrichten“ alle
Kürzel rechtsbündig untereinander und verbreitert Kästen, die dafür zu schmal sind. Als Kürzel gilt, was nach `^`, dem
Pfeil für Shift oder dem Zeichen für Alternate steht, oder etwas Kurzes nach mindestens zwei Leerzeichen.

Programme sprechen Objekte über ihre Nummer an. In Dialogen kommen neue Objekte deshalb ans Ende, und nur Löschen oder
Neunummerieren auf Wunsch ändert bestehende Nummern. Menüs sind immer der Reihe nach nummeriert. Der Editor meldet, wie
viele Objekte betroffen sind. Beim Speichern führt er die Namen in HRD-, DEF-, RSD-, DFN- und RSO-Dateien nach (mit
`.bak`-Kopie). RSM-Dateien passt er nicht an.

### Erweiterte Objekte

Checkboxen, runde Radioknöpfe, Gruppenrahmen, Überschriften und Knöpfe mit unterstrichener Taste kennt das AES von Atari
nicht. Dafür haben sich zwei Kennzeichnungen verbreitet, und der Editor versteht beide:

| | MagiC | MyDial / FlyDial |
|---|---|---|
| Kennzeichen | `WHITEBAK` und das obere Byte von `ob_state` | Nummer im oberen Byte von `ob_type` |
| Taste | Position im oberen Byte | `[` vor dem Buchstaben, nur bei Typ 18 |
| gezeichnet von | MagiC und XaAES, sonst cflib | einer Bibliothek im Programm |

Die MyDial-Objekte sehen aus wie mit der Originalbibliothek, Version 2.10; nur die Pfeile des Popup-Knopfs sind eigene.

Für neue Dialoge empfiehlt sich die MagiC-Art. Ohne Unterstützung bleiben es gewöhnliche Knöpfe, der Dialog ist also
weiter bedienbar. Angelegt werden erweiterte Objekte über das Plus-Menü; rechts wandeln „Art“ und „Taste“ vorhandene
Objekte um. „Ansicht → Erweiterte Objekte“ zeigt zum Vergleich, wie ein einfaches AES den Dialog zeichnet. Andere Nummern
in `ob_type` gehören dem jeweiligen Programm; sie bleiben erhalten und lassen sich als Zahl ändern.

MyDial kennt außerdem Knöpfe für die Tasten Undo (Typ 18 mit Bit 11 der Flags oder Typ 31) und Help (Typ 21).

Im Testmodus löst Alt mit dem unterstrichenen Buchstaben das Objekt aus, Strg+Z den Undo-Knopf und F1 den Help-Knopf.

### 3D-Objekte

„Ansicht → 3D-Objekte“ legt fest, nach wessen Art sie gezeichnet werden. Vorgabe ist das aktuelle EmuTOS. TOS 4.02 bis 4.04 auf dem
Falcon setzt den Text von Bedienelementen (`FL3DACT`) etwas anders, zeichnet um Hintergründe (`FL3DBAK`) mit `OUTLINED` außen eine
helle Linie und kennt weder gezeichnete Trennlinien noch unterstrichene Titel. „Ohne“ steht für alle älteren Fassungen; bis TOS 4.01
bleiben die 3D-Flags ohne Wirkung. Auch Alerts richten sich danach, denn Ataris TOS teilt den Kasten anders auf als EmuTOS. Die
Symbole darin sind immer die von EmuTOS. Einfarbige Icons ohne Text bekommen in Ataris TOS trotzdem dessen Hintergrund.

### Ausprobieren

„Testen“ (F5) in einem Dialog, Menü oder Alert lässt ihn bedienen wie auf dem Atari, ganz ohne Emulator. Knöpfe, Radioknöpfe
und Eingabefelder reagieren, Tab und die Pfeiltasten wechseln das Feld, die Eingabetaste löst den Default-Knopf aus, Esc
leert das Feld. Menüs klappen unter der Maus auf. Eine Zeile über dem Dialog meldet, was das Programm erfahren würde, etwa mit welchem
Objekt `form_do()` endet; der nächste Klick oder Tastendruck setzt den Test fort. Bei Alerts lässt sich der Default-Knopf wählen.

Der Test richtet sich nach dem Verhalten von EmuTOS, auch bei den erlaubten Zeichen in Eingabefeldern. An der Resource
ändert er nichts. Vom Programm gezeichnete Objekte (`G_USERDEF`) bleiben Platzhalter, das erste Menü erscheint wie ohne
Accessories, und Untermenüs öffnen sich nicht.

### Namen und Konstanten

F2 benennt das im Baum gewählte Element oder das in einem Dialog gewählte Objekt (rechts, „Name“). Bilder und TEDINFOs
heißen wie das Objekt, das sie zeigt. Erlaubt sind Buchstaben, Ziffern und `_`; wie lang ein Name sein darf, hängt von der
Namensdatei ab: 8 Zeichen in DEF, RSD und DFN, 16 in HRD, 32 in RSO. Neue und geänderte Namen kommen beim Speichern in
die vorhandenen Namensdateien; gibt es keine (oder nur eine RSM-Datei), entsteht eine HRD-Datei.

„Bearbeiten → Vorsilbe für Namen …“ stellt den Anfang des Dialognamens vor die Namen der Objekte, etwa `SET_OK` in `SETTINGS`. Sie
steht schon im Feld, wenn ein Objekt ohne Namen einen bekommt; vorhandene Namen bleiben, wie sie sind.

„Datei → Konstanten schreiben“ schreibt die Nummern von allem, was einen Namen hat, für

| Sprache | Datei | Verwendung |
|---|---|---|
| C | `.h` | `#include "NAME.h"` |
| Pascal (Pure Pascal, Free Pascal) | `.inc` | `{$I NAME.INC}` im Deklarationsteil |
| GFA-Basic 3 | `.lst` | mit MERGE einlesen; nach dem Umnummerieren vorher den alten Block löschen |
| Assembler (Devpac, Pure Assembler, vasm) | `.i` | `include NAME.I` |

Vom Editor geschriebene Dateien neben der Resource werden bei jedem Speichern erneuert, Dateien anderer Programme bleiben
unberührt. Namen, die eine Sprache nicht erlaubt oder nicht unterscheiden kann (Pascal und GFA-Basic achten nicht auf
Groß- und Kleinschreibung), meldet der Editor; sie stehen dann nur als Kommentar in der Datei.

### Quelltext statt RSC-Datei

„Datei → Als Quelltext schreiben“ schreibt die ganze Resource so, dass sie fest ins Programm kommt, etwa für ein Accessory
ohne RSC-Datei daneben.

| Sprache | Datei | Verwendung |
|---|---|---|
| C (Pure C, AHCC, gcc mit gemlib) | `.rsh` | in einem Modul einbinden, einmal `name_rsc_init()` aufrufen |
| Pascal | `.pas` | Unit; einmal `name_init(wchar, hchar, width)` aufrufen |
| Assembler | `.s` | Tabellen `name_rsc_trees`, `_strings` und `_images`; vor dem ersten Zeichnen `rsrc_obfix` für alle Objekte |

`name_rsc_tree[n]`, `name_rsc_string[n]` und `name_rsc_image[n]` (in Pascal Funktionen) ersetzen `rsrc_gaddr`. Die Nummern
liefern weiterhin die Konstanten. Farb-Icons erscheinen nur einfarbig, weil erst `rsrc_load` sie für den Bildschirm
umwandelt, und die Zeichenfunktion für `G_USERDEF` trägt das Programm ein (`ub_code` im USERBLK). Auch diese Dateien erneuert der Editor beim Speichern.

### Kommentare

Umschalt+F2 kommentiert das im Baum gewählte Element oder das in einem Dialog gewählte Objekt, etwa „nur sichtbar, wenn
eine Datei offen ist“. Die Felder dafür liegen unter dem Baum und zeigen immer die Kommentare zum geöffneten Element und
zum gewählten Objekt. Möglich sind drei Zeilen mit je 250 Zeichen.

Kommentare stehen in der RSO-Datei, dem Format von ORCS; andere Namensdateien haben keinen Platz dafür. Fehlt sie, legt
der Editor sie beim Speichern an. Hat das Element oder Objekt einen Namen, erscheint der Kommentar auch in den
Konstanten-Dateien: kurze in der Zeile der Konstanten, längere darüber, Umlaute dort als `ae`, `oe` und `ue`.

### Hilfetexte für BubbleGEM

BubbleGEM zeigt Hilfe in Sprechblasen; die Texte stehen in einer BGH-Datei neben der Resource. Der Editor liest `NAME.BGH` beim Öffnen
und schreibt sie beim Speichern. Die Felder dafür liegen unter „Sprechblasen“, einem Reiter neben den Kommentaren (Strg+F2): ein Text für den Dialog,
das Menü oder den Alert als Ganzes, einer für das gewählte Objekt und bei Alerts einer für jeden Knopf. Eine neue Zeile im Feld ist ein Zeilenumbruch in der Blase.
BubbleGEM zeigt höchstens 255 Zeichen; bei längeren Texten warnt der Editor.

Bekommen Bäume, Objekte oder Alerts neue Nummern, ziehen die Hilfetexte mit; alle anderen Zeilen der Datei bleiben, wie sie sind.
„Gemeinsame Texte“ zeigt die Abschnitte `More` und `User`: `>12` in einem Hilfetext zeigt Text 12 aus `More`, die Texte in `User` ruft das Programm selbst ab.
Ein Klick mit der rechten Maustaste im Testmodus zeigt die Sprechblase. Die binäre Form der Dateien (`#BGB`) meldet der Editor und lässt sie unverändert.

### Suchen und ersetzen

Strg+F öffnet die Suche unter den Editoren. Sie durchsucht Texte, Schablonen, Namen, Kommentare und Hilfetexte der ganzen Resource,
auch noch nicht gespeicherte; `T3`, `T3.O14` und `S5` springen zu Baum, Objekt oder String mit dieser Nummer. Eingabetaste und
Pfeiltasten gehen von Treffer zu Treffer, der Editor zeigt jeweils das Objekt. Mit „Platzhalter“ steht `*` für beliebige Zeichen, `?` für eines
und `[a-z]` für eines davon; verglichen wird dann der ganze Text, und ersetzen lässt sich nichts.

Ersetzt wird in allen angehakten Texten; Namen, Kommentare und Hilfetexte bleiben unberührt. Menüs passen sich den neuen Längen an, unterstrichene
Tasten bleiben erhalten. Was einen Alert oder eine Schablone zerstören würde, wird ausgelassen und gemeldet.
„Ersetzung zurücknehmen“ macht die letzte Ersetzung in allen Elementen auf einmal rückgängig.

### Übersetzen

„Datei → Übersetzen → Tabelle der Texte schreiben“ legt eine CSV-Datei mit allen Texten der Resource an, etwa für
LibreOffice Calc (Zeichensatz UTF-8, Trennzeichen Semikolon). Jede Sprache bekommt eine eigene Spalte; leere Zellen
bleiben unübersetzt. Gibt es schon eine Resource in der anderen Sprache mit gleichem Aufbau, füllt „Aus RSC-Datei
füllen“ die Spalte daraus.

„Übersetzte Tabelle einlesen“ zeigt für jede Sprache, wie viel übersetzt ist und wo es klemmt, und legt für alle
angehakten Sprachen eigene Dateien neben dem Original an, etwa `QED_EN.RSC` und `QED_FR.RSC`, samt Namensdateien. Das
Original bleibt unverändert. Sind die Dateien schon da, werden sie nach Rückfrage neu geschrieben; Anpassungen darin
gehen dabei verloren. Statt dessen lässt sich eine Sprache auch in die geöffnete Datei übernehmen.

- Nicht übernommen werden Texte mit Zeichen, die der Atari nicht hat, Schablonen mit einer anderen Zahl von
  Eingabestellen, Alerts mit anderem Aufbau und Texte, deren Original nicht mehr in der Resource steht.
- Hinweise gibt es bei Texten, die nicht in ihr Objekt passen, bei zu langen Alert-Zeilen, bei anderen Platzhaltern
  (`%s`, `%d`) und wenn eine unterstrichene Taste wechselt.
- In Menüs rücken Titel und Kästen für die neuen Textlängen zurecht, Tastenkürzel stehen wieder am rechten Rand.

Nach Änderungen am Original schreibt man die Tabelle über die alte: Übersetzungen unveränderter Texte bleiben, und leere
Zellen zeigen, was noch fehlt. Weitere Spalten der Tabelle gelten als Sprachen und bleiben erhalten.

### Dateien vergleichen

„Datei → Mit anderer Datei vergleichen“ öffnet einen Reiter mit allen Unterschieden zu einer anderen Resource, etwa einer
älteren Fassung (auch `.bak`) oder einer Sprachfassung. Wer die geöffnete Datei selbst wählt, sieht die Änderungen seit
dem letzten Speichern.

- Beide Fassungen stehen nebeneinander: Geändertes ist orange umrahmt, was es nur hier gibt grün, was es nur dort gibt
  rot. Bei Bildern sind verschiedene Pixel rot unterlegt.
- Eingefügte oder verschobene Elemente und Objekte bringen den Vergleich nicht durcheinander. Eine Zeile oben sagt, ob
  dieselbe Header-Datei zu beiden Fassungen passt.
- „Andere Fassung übernehmen“ holt ein Element aus der anderen Datei, „Hierher kopieren“ eines, das hier fehlt.
- Unter „Nicht beachten“ lassen sich Texte, Lage und Größe, Aussehen und Namen ausblenden. Was ausgeblendet ist, bleibt
  auch beim Übernehmen unverändert: So bekommt ein übersetzter Dialog eine neue Anordnung und behält seine Texte.

Zeigen zwei Dialoge verschiedene Fassungen desselben Bildes, steht der Unterschied beim Bild, nicht beim Dialog.

### Texte

Alle Felder arbeiten im Atari-Zeichensatz, auch mit Steuerzeichen; die Tabelle rechts fügt jedes Zeichen ein.

- **Alerts:** Symbol, Zeilen und Knöpfe einzeln oder als Alert-String, mit Vorschau wie von `form_alert()` und
  Hinweisen auf die Grenzen von EmuTOS und Atari-TOS.
- **TEDINFOs:** Text, Schablone und Gültigkeit untereinander, dazu Schrift (auch GDOS), Ausrichtung, Rahmen und
  Farben. `te_txtlen` und `te_tmplen` folgen den Texten.

## Speichern

- Bleibt die Länge gleich, ändert der Editor nur die betroffenen Bytes. Sonst rückt der Rest der Datei, und alle
  Verweise werden angepasst. Unbekannte Daten bleiben erhalten.
- Vor dem Schreiben wird das Ergebnis neu eingelesen und mit dem Arbeitsstand verglichen.
- Beim ersten Überschreiben entsteht eine Kopie des Originals (`NAME.RSC.bak`).
- Im Standardformat ist bei 64 KB für den Teil vor den Farb-Icons Schluss; der Editor meldet das.
- Das große Format (Interface-Format) hat diese Grenze nicht, `rsrc_load` kann es aber nicht laden; das Programm braucht
  eine eigene Laderoutine. Die Übersicht der Datei warnt davor.

## Tests

```
python3 tests/run.py
python3 tests/run.py --corpus ~/Atari:~/src    # zusätzlich mit echten Dateien, nur lesend
```

Qt läuft ohne Fenster, und die Einstellungen des Editors bleiben unberührt.

`tests/real_aes.py` lässt ein echtes AES die Dialoge und Menüs einer Datei zeichnen und vergleicht jedes Pixel mit der Zeichnung
des Editors. Nötig sind ein QEMU mit den Atari-Maschinen (`atari-st`, `atari-tt` …), die mtools und ein ROM von TOS ab 1.04 oder EmuTOS:

```
python3 tests/real_aes.py --rom TOS206DE.IMG --pictures unterschiede DATEI.RSC
```

Die Maschine richtet sich nach dem ROM, QEMU läuft ohne Fenster und Ton. Mit einem ROM von TOS 4 startet stattdessen ein Falcon in Hatari, mit 16 oder (`--colors 256`) 256 Farben. `run.py` startet diesen Vergleich nicht.

## Aufbau

| Datei | Zweck |
|---|---|
| `src/editor.py` | Hauptfenster |
| `src/document.py` | geöffnete Datei, Elemente mit Stand und Rückgängig-Verlauf |
| `src/writer.py` | Änderungen in die RSC-Datei schreiben |
| `src/imageeditor.py`, `src/canvas.py`, `src/pixels.py` | Pixeleditor, Zeichenfläche, Rechenschritte |
| `src/objecteditor.py` | Editor für Dialoge und Menüs |
| `src/retype.py` | Umwandeln von Objekten in andere Typen |
| `src/imageexport.py` | PNG-Dateien und Ziehen aus dem Fenster heraus |
| `src/img.py` | GEM-Bilder (IMG, XIMG) |
| `src/trial.py` | Ausprobieren von Dialogen, Menüs und Alerts |
| `src/extobj.py` | erweiterte Objekte von MagiC und MyDial |
| `src/imageimport.py` | Umwandlung von Bildern aus anderen Programmen, Anpassungsdialog |
| `src/clip.py` | Elemente in der Zwischenablage |
| `src/templates.py` | Vorlagen für Dialoge und Bausteine |
| `src/create.py` | leere Dateien, neue und kopierte Elemente |
| `src/objtree.py` | Aufbau der Objektbäume: Anlegen, Löschen, Umordnen, Menüs |
| `src/namefiles.py` | hält Namensdateien aktuell |
| `src/header.py` | Konstanten für C, Pascal, GFA-Basic und Assembler |
| `src/source.py` | Resource als Quelltext für C, Pascal und Assembler |
| `src/texteditors.py` | Editoren für Strings, Alerts und TEDINFOs |
| `src/compare.py`, `src/compareview.py` | Vergleich zweier Resourcen |
| `src/bgh.py`, `src/helppanel.py` | Hilfetexte für BubbleGEM: Datei und Eingabe |
| `src/notepanel.py` | Kommentare zu Elementen und Objekten |
| `src/search.py`, `src/searchpanel.py` | Suchen und Ersetzen |
| `src/translation.py`, `src/translationdialog.py` | Tabelle der Texte für Übersetzungen |
| `src/views.py`, `src/theme.py` | Übersichten; Symbole, GEM-Schrift und Zeichenhilfen |
| `src/rsc.py` | Parser für RSC- und Namensdateien |
| `src/objdraw.py`, `src/dialogs.py`, `src/alerts.py`, `src/render.py`, `src/mforms.py` | Zeichnen wie AES und VDI |
| `src/filemap.py`, `src/objinfo.py` | Belegungsplan, Beschreibungen von Typen, Flags und Status |
| `src/i18n.py`, `src/lang_en.py` | Sprachwahl und englische Texte |
| `src/fonts.py`, `src/palettes.py`, `src/alerticons.py` | Systemschriften, Paletten und Alert-Symbole aus EmuTOS |
| `tools/makefont.py` | erzeugt `src/gemsystem.ttf` |

Die Kommentare sind englisch. Die Oberflächentexte im Code sind deutsch und dienen zugleich als Schlüssel für die
Übersetzung.

## Quellen

- [EmuTOS](https://emutos.sourceforge.io/): AES, VDI und `tools/erd.c` sind die Referenz für Format und Darstellung;
  Schriften, Paletten und Alert-Symbole stammen von dort.
- [rscview](https://github.com/th-otto/rscview) von Thorsten Otto: Quelle für das RSO-Format von ORCS.
- Erweiterte Objekte: Dokumentation zu MagiC 3 und ORCS-Anleitung (Anhang A), beide bei
  [tho-otto.m68k.eu](https://tho-otto.m68k.eu/hypview/); das Aussehen folgt [cflib](https://github.com/freemint/cflib).

## Lizenz

Copyright (C) 2026 Christian Quante

Dieses Programm ist freie Software. Es darf unter den Bedingungen der GNU General Public License, wie von der Free
Software Foundation veröffentlicht, weitergegeben und verändert werden, entweder gemäß Version 2 der Lizenz oder
(nach Wahl) jeder späteren Version. Siehe [LICENSE](LICENSE).

Enthaltene Arbeiten anderer:

- Systemschriften, Paletten und Alert-Symbole in `src/fonts.py`, `src/palettes.py` und `src/alerticons.py`: aus
  EmuTOS, Copyright (C) 2001–2022 The EmuTOS development team, GPL 2 oder neuer. `src/gemsystem.ttf` ist aus der
  8×16-Schrift von EmuTOS erzeugt und steht unter derselben Lizenz. Die Bildschirmfotos zeigen Dateien aus EmuTOS.
- `src/icons/`: aus KDE Breeze, LGPL 3 oder neuer, siehe [src/icons/README](src/icons/README).

PyQt6 liegt nicht bei; es steht unter der GPL 3 oder einer kommerziellen Lizenz.
