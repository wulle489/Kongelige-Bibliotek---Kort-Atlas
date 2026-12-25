Kongelige Bibliotek - Kort & Atlas 0.1.2
========================================
Uafhængigt QGIS-plugin. Ikke et officielt plugin fra Det Kgl. Bibliotek.

INSTALLATION
QGIS > Plugins > Administrér og installér plugins > Installér fra ZIP.
Internt plugin-id og dataindstillinger er uændrede fra 0.1.1.
Hvis pluginpakken indeholder kb_katalog.json.gz, kan den bruges direkte
uden valg af filer i en ren QGIS-profil.

VED EGEN DATA (som hidtil)
Data… > Vælg oprindelige datafiler…:
1. Den fulde kb_kort.json fra kataloghentningen (output_hele_kb).
2. Resultatmappen fra verdensmatch 0.4.8 (kb_match_<tid>).
3. Valgfrit: mappen resultater fra kandidatgennemgang 0.4.9.
Hvis disse valg er gemt fra en tidligere version, indlæses de automatisk.

SAMLET KATALOG OG DISTRIBUTION
Data… > Eksportér samlet katalog… gemmer kb_katalog.json.gz.
Det er et selvstændigt, versioneret, komprimeret JSON-katalog med
metadata, billedhenvisninger og geografiske referencepunkter for alle
indlæste kort med mindst én reference. Det inkluderer ikke kort uden
reference og indeholder ingen billedfiler. Kataloget kan læses direkte
via Data… > Åbn samlet katalog…; ingen oprindelige filer nødvendige.
Data… > Byg pluginpakke med data… bygger en ny komplet QGIS-ZIP med
kataloget indbygget. Test installationen i en ren QGIS-profil.
Det er en selvstændig test-/distributionspakke. Den automatiske
opdatering fra en offentlig GitHub-URL er endnu ikke implementeret.
Når en offentlig repo er fastlagt, kan kataloget hostes særskilt og
opdateres uafhængigt af pluginversionen. Kildekode på GitHub,
plugin-ZIP via QGIS' pluginregister; kataloget kan ligge i ZIP eller
som separat GitHub-releaseaktiv. Se DATA_SOURCES.txt før udgivelse.
Katalogpakningen har ingen eksterne biblioteksafhængigheder.

PANEL OG SØGNING
Det geografiske område udvides 50 % på hver side – i alt 2 gange
bredden og højden. Ved indtastet fritekst er søgefeltets område 10
gange billedvinduets bredde og højde omkring samme centrum.
Kendt målestok skal ligge inden for +/- en faktor 10 af billedvinduets
målestok. Kort uden eksplicit målestok anvender som hidtil et
vejledende detaljeringsfilter efter sted-/områdtype og genre.
Én række per KB-id. Søg i titel, dato, emneord, stednavn, ophav og KB-id.
Sortering i begge retninger efter titel, udgivelsesdato og målestok.
Dato: første firetegns-årstal, ? erstattet med 0 (16?? -> 1600).
Ukendte datoer og målestokke sidst. Dansk alfabetisk titelsortering.
Titler, miniaturebilleder og kompakte metadata venstrestillet.

BILLEDER
Dobbeltklik et kort, eller vælg det og klik Åbn hos KB.
Åbn billede henter den fulde JPEG via katalogets image_uri, eller en
full/full-variant af KB's miniatureadresse. Før hentning vises KB's
ophavsretstekst og en bekræftelse, medmindre teksten er præcis
'Materialet er fri af ophavsret'. Manglende tekst udløser også en advarsel.
Hentningen er asynkron, med fremdrift og afbrydelsesmulighed. Billedet
skrives til en midlertidig JPEG-fil og åbnes derpå i systemets
standardbilledfremviser. Grænsen er 1 GB per billede.
Miniaturer hentes fortsat kun ved synlige rækker, højst to samtidige
forespørgsler; lokal disk- og hukommelsescache.

BEGRÆNSNINGER
Det geografiske filter anvender referencepunkter, ikke dokumenterede
kortafgrænsninger. De grove områder er vejledende.
Kreditering og brugsrettigheder for katalogmetadata og alle lokale
geografiske kilder skal afklares inden offentlig distribution.
