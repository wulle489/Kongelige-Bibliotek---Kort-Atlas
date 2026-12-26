Kongelige Bibliotek - Kort & Atlas — web 0.1.1
================================================
Statisk Leaflet 1.9.4-webbrowser, ingen database, ingen API-nøgle og
ingen egen backend. Samme katalogformat som QGIS-pluginet 0.1.2.

LOKAL TEST (Windows)
1. Pak hele ZIP-filen ud i en mappe.
2. Dobbeltklik Start_lokal_test.bat, eller kør python serve.py i
   OSGeo4W Shell. Websiden åbnes på en lokal HTTP-adresse.
3. Der medfølger et lille prøvekatalog fra den tidligere KB-test
   (294 kort med referencepunkter, IKKE det fulde katalog).
4. Læg den eksporterede kb_katalog.json.gz i webmappen (ved siden af
   index.html). Ved næste sideindlæsning bruges filen automatisk.
   Eksportér fra QGIS: Data… > Eksportér samlet katalog.
   Prøvekataloget bruges kun, hvis hovedkataloget ikke findes (404).
5. Brug en opdateret browser med understøttelse af DecompressionStream.

HVORFOR EN LOKAL HTTP-ADRESSE?
Start_lokal_test.bat er kun til lokal afprøvning. Et dobbeltklik på
index.html åbner en file://-adresse, hvor moderne browsere typisk
blokerer JavaScripts automatiske hentning af lokale datafiler.
Desuden kræver OSM-tjenesten en korrekt HTTP Referer ved webbrug;
file://-sider sender normalt ikke en gyldig henvisning. Der anmodes
derfor ikke om OSM-kortfliser i file://-tilstand.
Ved udgivelse på GitHub Pages fungerer siden via HTTPS og kræver
hverken .bat, Python eller en lokal server. Den bruger automatisk
katalogfilen på samme webadresse som HTML-siden.

WEBVÆRKTØJ
Panorering og zoom opdaterer resultatlisten. Kun referencepunkter
inden for det aktuelle synlige kortudsnit findes i resultatlisten,
også ved tekstsøgning. Kortets aktuelle nominelle
målestok (beregnet med Web Mercator ground resolution ved kortets
midte og 96 dpi CSS-pixels) anvendes med faktor 10 i begge retninger.
Samme geografiske fallback ved ukendt målestok som QGIS.
Webmålestokken er omtrentligt, da den fysiske pixels størrelse varierer.
Sortering efter titel, udgivelsesdato og målestok begge retninger.
Klik på et grønt punkt for at indsnævre listen til de pågældende kort.
Vis på kort centrerer på kortets referencepunkt. Ét resultat per KB-id.
Åbn hos KB åbner katalogposten. Åbn billede åbner billedet i fuld
opløsning i en ny fane efter evt. ophavsretsadvarsel.
Miniaturer hentes kun tæt på det synlige listeudsnit, højst to
samtidige anmodninger. Listen viser 32 resultater ad gangen.
Kortreferencer er navigationspunkter, ikke faktiske kortafgrænsninger.
Data og kortbilleder må ikke antages at være frit redistribuerbare.

GITHUB PAGES
Webmappen kan publiceres som et statisk site. Læg index.html, style.css,
app.js, catalog.js, icon.png samt dit kb_katalog.json.gz i samme mappe.
Aktivér GitHub Pages for den gren/mappe, hvor filerne ligger.
Testkataloget kan fjernes, når det fulde katalog er lagt ind.
serve.py og Start_lokal_test.bat er kun til lokal test.
Den fulde katalogfil kan udskiftes uden at ændre webkoden.
Denne pakke er IKKE offentliggjort. Afklar genbrug af KB-katalogmetadata
og de lokale geografiske datakilder før offentlig distribution.
Ikonet er en illustration baseret på det ønskede krone-/atlas-motiv;
afklar evt. brug af institutionens logo før offentlig udgivelse.

KORTTJENESTE
Leaflet 1.9.4 indlæses via versionsfast CDN med SRI; baggrundskort
fra https://tile.openstreetmap.org/{z}/{x}/{y}.png med synlig kreditering
og webreferer ved HTTP(S)-brug.
Der hentes ikke baggrundskort til offlinebrug. OSM's servere er en
begrænset fælles tjeneste; ved større offentlig trafik skal en
passende tile-tjeneste benyttes.
https://operations.osmfoundation.org/policies/tiles/
https://leafletjs.com/

Datakilder fremgår i websiden. Ingen kortbilleder medfølger.
Uafhængig prototype, ikke officiel udgivelse fra Det Kgl. Bibliotek.
