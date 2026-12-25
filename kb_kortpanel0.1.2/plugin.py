from collections import OrderedDict
from pathlib import Path
import hashlib
import math
import os
import re
import tempfile
import time
from urllib.parse import urlsplit, urlunsplit

from qgis.PyQt.QtCore import (Qt, QAbstractListModel, QModelIndex, QSize, QRect,
    QPoint, QTimer, QUrl, QSettings, QStandardPaths)
from qgis.PyQt.QtGui import QIcon, QPixmap, QFont, QFontMetrics, QDesktopServices, QPalette
from qgis.PyQt.QtWidgets import (QDockWidget, QWidget, QVBoxLayout, QHBoxLayout,
    QLabel, QLineEdit, QComboBox, QPushButton, QListView,
    QStyledItemDelegate, QStyle, QAbstractItemView, QDialog, QFileDialog,
    QDialogButtonBox, QMessageBox, QFormLayout, QProgressDialog, QApplication, QMenu)
try:
    from qgis.PyQt.QtGui import QAction
except ImportError:
    from qgis.PyQt.QtWidgets import QAction
from qgis.PyQt.QtNetwork import QNetworkRequest, QNetworkReply
from qgis.core import (QgsProject, QgsCoordinateReferenceSystem, QgsCoordinateTransform,
                      QgsPointXY, QgsNetworkAccessManager)

from .catalog import (read_catalog, select, ratio_string, fallback_kind, DETAIL,
                      in_expanded_view, sort_results, free_rights)
from .distribution import FILE_NAME, read_catalog_pack, write_catalog, write_plugin_pack

# Scoped enum names in Qt6; unscoped names in earlier Qt5 builds.
def enum(cls, group, name):
    return getattr(getattr(cls,group,cls),name)

# Use values from the correct enum groups in both PyQt5 and PyQt6.
DISPLAY=enum(Qt,"ItemDataRole","DisplayRole")
TOOLTIP=enum(Qt,"ItemDataRole","ToolTipRole")
USER=enum(Qt,"ItemDataRole","UserRole")
CENTER=enum(Qt,"AlignmentFlag","AlignCenter")
LEFT=enum(Qt,"AlignmentFlag","AlignLeft")
TOP=enum(Qt,"AlignmentFlag","AlignTop")
WRAP=enum(Qt,"TextFlag","TextWordWrap")
def flag_value(v):return int(getattr(v,"value",v))
TEXT_FLAGS=flag_value(LEFT)|flag_value(TOP)|flag_value(WRAP)
KEEP=enum(Qt,"AspectRatioMode","KeepAspectRatio")
SMOOTH=enum(Qt,"TransformationMode","SmoothTransformation")
RIGHT_DOCK=enum(Qt,"DockWidgetArea","RightDockWidgetArea")
SCROLL_PIXEL=enum(QAbstractItemView,"ScrollMode","ScrollPerPixel")
SINGLE=enum(QAbstractItemView,"SelectionMode","SingleSelection")
SELECTED=enum(QStyle,"StateFlag","State_Selected")
WINDOW=enum(QPalette,"ColorRole","Window")
TEXT=enum(QPalette,"ColorRole","Text")
BASE=enum(QPalette,"ColorRole","Base")
MID=enum(QPalette,"ColorRole","Mid")
HIGHLIGHT=enum(QPalette,"ColorRole","Highlight")
HIGHLIGHTED_TEXT=enum(QPalette,"ColorRole","HighlightedText")
CACHE_MAX=64*1024*1024
PREFIX="KBKortAtlas/"
PLUGIN_NAME="Kongelige Bibliotek - Kort & Atlas"

def kb_thumb(value):
    """Only request original KB image URLs; upgrade HTTP; reject unexpected hosts/credentials."""
    try:
        p=urlsplit(value)
        if p.hostname!="kb-images.kb.dk" or p.username or p.password or p.port not in (None,80,443) or p.scheme not in ("http","https"):
            return ""
        return urlunsplit(("https","kb-images.kb.dk",p.path,p.query,""))
    except (ValueError,TypeError):
        return ""

def full_image_url(card):
    # Use the actual image_uri in the catalogue. For older records with only an
    # IIIF thumbnail URL, replace only the IIIF size component.
    url=kb_thumb(card.image)
    if url and urlsplit(url).path.lower().endswith("/full/full/0/native.jpg"):
        return url
    thumb=kb_thumb(card.thumbnail)
    if thumb:
        p=urlsplit(thumb)
        path=re.sub(r"/full/[^/]+/0/native\.jpg$","/full/full/0/native.jpg",p.path,flags=re.I)
        if path.lower().endswith("/full/full/0/native.jpg"):
            return urlunsplit((p.scheme,p.netloc,path,p.query,""))
    return ""

def kb_link(value, kid):
    try:
        p=urlsplit(value)
        if p.scheme=="https" and p.hostname=="digitalesamlinger.kb.dk" and p.port in (None,443) and not p.username and not p.password:
            return value
    except (ValueError,TypeError):
        pass
    return "https://digitalesamlinger.kb.dk/maps/kortsa/2012/jul/kortatlas/"+kid+"/da"

def subtitle(card, ref):
    if card.scales:
        scale=" / ".join(ratio_string(x) for x in card.scales[:3])
        if len(card.scales)>3:scale+=" …"
    else:
        scale=DETAIL[fallback_kind(ref,card)][2]+" · ukendt målestok"
    return " · ".join(x for x in (card.date,card.geographic or ref.place,scale) if x)

def creator_text(card):
    return "Ophav: "+(card.creators or "Ikke angivet")

class MapModel(QAbstractListModel):
    def __init__(self,parent=None):
        super().__init__(parent)
        self.rows=[]
    def rowCount(self,parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.rows)
    def data(self,index,role=DISPLAY):
        if not index.isValid() or not (0<=index.row()<len(self.rows)):return None
        card,ref=self.rows[index.row()]
        if role==DISPLAY:return card.title
        if role==TOOLTIP:
            return "\n".join(filter(None,[card.title,subtitle(card,ref),creator_text(card),ref.place,
                ref.explanation,card.scale_text, "Ophavsret: "+(card.rights or "Ikke angivet")]))
        return None
    def replace(self,rows):
        self.beginResetModel();self.rows=rows;self.endResetModel()

class ThumbnailStore:
    """Bounded disk/memory cache and at most two asynchronous network requests."""
    def __init__(self, owner):
        self.owner=owner
        self.manager=QgsNetworkAccessManager.instance()
        cache=QStandardPaths.writableLocation(enum(QStandardPaths,"StandardLocation","CacheLocation"))
        self.directory=Path(cache)/"kb_kortpanel_thumbnails"
        self.pixmaps=OrderedDict()
        self.pending={}
        self.failed=set()
        try:
            self.directory.mkdir(parents=True,exist_ok=True)
            files=sorted(self.directory.glob("*.jpg"),key=lambda x:x.stat().st_mtime,reverse=True)
            total=0
            for f in files:
                total+=f.stat().st_size
                if total>CACHE_MAX:
                    f.unlink(missing_ok=True)
        except OSError:pass
    def path(self,url):
        return self.directory/(hashlib.sha256(url.encode()).hexdigest()+".jpg")
    def get(self,url):
        if url in self.pixmaps:
            self.pixmaps.move_to_end(url);return self.pixmaps[url]
        return None
    def remember(self,url,pix):
        self.pixmaps[url]=pix;self.pixmaps.move_to_end(url)
        while len(self.pixmaps)>180:self.pixmaps.popitem(last=False)
    def request(self,url):
        if not url or url in self.pending or url in self.failed or self.get(url) is not None:return
        try:
            path=self.path(url)
            if path.exists():
                pix=QPixmap(str(path))
                if not pix.isNull():
                    self.remember(url,pix)
                    self.owner.list.viewport().update();return
                path.unlink(missing_ok=True)
        except OSError:pass
        if len(self.pending)>=2:return
        request=QNetworkRequest(QUrl(url))
        request.setRawHeader(b"User-Agent",b"KB-Kortpanel-QGIS/0.1 (thumbnail browser)")
        try:
            request.setAttribute(enum(QNetworkRequest,"Attribute","RedirectPolicyAttribute"),
                                 enum(QNetworkRequest,"RedirectPolicy","SameOriginRedirectPolicy"))
        except AttributeError:pass
        if hasattr(request,"setTransferTimeout"):request.setTransferTimeout(12000)
        reply=self.manager.get(request)
        self.pending[url]=reply
        reply.downloadProgress.connect(lambda received,total,r=reply:r.abort() if max(received,total)>3*1024*1024 else None)
        reply.finished.connect(lambda u=url,r=reply:self.finished(u,r))
    def finished(self,url,reply):
        if self.pending.get(url) is not reply:
            reply.deleteLater();return
        self.pending.pop(url,None)
        try:
            if reply.error()==enum(QNetworkReply,"NetworkError","NoError"):
                data=bytes(reply.readAll())
                pix=QPixmap()
                if len(data)<=3*1024*1024 and pix.loadFromData(data) and not pix.isNull():
                    self.remember(url,pix)
                    try:self.path(url).write_bytes(data)
                    except OSError:pass
                else:self.failed.add(url)
            else:self.failed.add(url)
        finally:
            reply.deleteLater()
        if self.owner:
            self.owner.list.viewport().update()
            self.owner.thumb_timer.start(100)
    def stop(self):
        self.owner=None
        for url,reply in list(self.pending.items()):
            self.pending.pop(url,None)
            reply.abort()
        self.pixmaps.clear()

class CardDelegate(QStyledItemDelegate):
    THUMB_HEIGHT=100
    def __init__(self,owner):
        super().__init__(owner.list)
        self.owner=owner
    def fonts(self,option):
        title=QFont(option.font);title.setBold(True)
        body=QFont(option.font);body.setBold(False)
        body.setPointSizeF(max(7.5,body.pointSizeF()-1))
        return title,body
    def layout(self,option,index,width):
        card,ref=self.owner.model.rows[index.row()]
        title,body=self.fonts(option)
        width=max(60,width-12)
        def height(value,font):
            fm=QFontMetrics(font)
            return max(fm.height(),fm.boundingRect(QRect(0,0,width,16000),TEXT_FLAGS,value).height())
        return (height(card.title,title),height(subtitle(card,ref),body),height(creator_text(card),body))
    def sizeHint(self,option,index):
        width=max(150,self.owner.list.viewport().width())
        if not index.isValid():return QSize(width,120)
        th,mh,ch=self.layout(option,index,width)
        return QSize(width,th+self.THUMB_HEIGHT+mh+ch+12)
    def paint(self,painter,option,index):
        card,ref=self.owner.model.rows[index.row()]
        rect=option.rect
        th,mh,ch=self.layout(option,index,rect.width())
        painter.save()
        painter.setClipRect(rect)
        selected=bool(option.state & SELECTED)
        palette=option.palette
        fg=palette.color(HIGHLIGHTED_TEXT if selected else TEXT)
        painter.fillRect(rect,palette.color(HIGHLIGHT if selected else BASE))
        title,body=self.fonts(option)
        x=rect.left()+6;w=max(1,rect.width()-12);y=rect.top()+4
        painter.setPen(fg);painter.setFont(title)
        painter.drawText(QRect(x,y,w,th),TEXT_FLAGS,card.title);y+=th+2
        thumb=QRect(x,y,w,self.THUMB_HEIGHT)
        url=kb_thumb(card.thumbnail);pix=self.owner.thumbs.get(url)
        if pix and not pix.isNull():
            # No cropping, and left-align to precisely the same edge as the text.
            scaled=pix.scaled(thumb.size(),KEEP,SMOOTH)
            painter.drawPixmap(thumb.left(),thumb.top(),scaled)
        else:
            placeholder=QRect(x,y,min(140,w),self.THUMB_HEIGHT)
            painter.fillRect(placeholder,palette.color(WINDOW))
            painter.setFont(body);painter.setPen(palette.color(MID))
            label="Intet preview" if not url or url in self.owner.thumbs.failed else "Henter miniature…"
            painter.drawText(placeholder,TEXT_FLAGS,label)
        y+=self.THUMB_HEIGHT+2
        painter.setFont(body);painter.setPen(fg)
        painter.drawText(QRect(x,y,w,mh),TEXT_FLAGS,subtitle(card,ref));y+=mh
        painter.drawText(QRect(x,y,w,ch),TEXT_FLAGS,creator_text(card))
        painter.setPen(palette.color(MID));painter.drawLine(x,rect.bottom(),rect.right()-6,rect.bottom())
        painter.restore()

class DataDialog(QDialog):
    def __init__(self,parent,settings):
        super().__init__(parent);self.setWindowTitle("Vælg KB-data");self.resize(630,190)
        form=QFormLayout(self);self.fields=[]
        for title,key,is_file in [("KB-katalog (kb_kort.json)","catalog",True),("Matchmappe (0.4.8)","base",False),
                                  ("Forslagsmappe (valgfri)","review",False)]:
            line=QLineEdit(str(settings.value(PREFIX+key,"") or ""));button=QPushButton("…")
            row=QHBoxLayout();row.addWidget(line);row.addWidget(button)
            form.addRow(title,row);self.fields.append(line)
            button.clicked.connect(lambda checked=False, field=line, file_mode=is_file: self.browse(field, file_mode))
        note=QLabel("Matchmappen skal indeholde udgivelsesindekset. Vælg evt. mappen resultater fra kandidatgennemgangen.")
        note.setWordWrap(True);form.addRow(note)
        box=QDialogButtonBox(enum(QDialogButtonBox,"StandardButton","Ok")|enum(QDialogButtonBox,"StandardButton","Cancel"))
        box.accepted.connect(self.accept);box.rejected.connect(self.reject);form.addRow(box)
    def browse(self,line,is_file):
        if is_file:path,_=QFileDialog.getOpenFileName(self,"Vælg kb_kort.json",line.text(),"JSON (*.json)")
        else:path=QFileDialog.getExistingDirectory(self,"Vælg mappe",line.text())
        if path:line.setText(path)
    def paths(self):return [line.text().strip() for line in self.fields]

class FullImageDownload:
    """Download only the selected JPEG, streaming to an OS temporary file."""
    MAX_BYTES=1024**3
    def __init__(self,owner):
        self.owner=owner
        self.manager=QgsNetworkAccessManager.instance()
        self.directory=Path(tempfile.gettempdir())/"KB_Kort_Atlas_full"
        self.reply=None
        self.progress=None
        self.output=None
        self.path=None
        self.url=None
        self.written=0
        self.problem=""
        self.cancelled=False
        self.ready={}
        try:
            self.directory.mkdir(parents=True,exist_ok=True)
            cutoff=time.time()-2*86400
            for file in self.directory.glob("object*-*.jpg"):
                try:
                    if file.stat().st_mtime<cutoff:file.unlink()
                except OSError:pass
        except OSError:pass
    def busy(self):
        return self.reply is not None
    def start(self,card,url):
        if self.busy():return
        path=self.ready.get(url)
        if path and path.is_file():
            self.open_file(path);return
        try:
            self.directory.mkdir(parents=True,exist_ok=True)
            fd,name=tempfile.mkstemp(prefix=card.id+"-",suffix=".jpg",dir=str(self.directory))
            self.path=Path(name)
            self.output=os.fdopen(fd,"wb")
        except OSError as exc:
            QMessageBox.warning(self.owner,"Kunne ikke hente billede",str(exc));return
        self.url=url;self.written=0;self.problem="";self.cancelled=False
        self.progress=QProgressDialog("Henter fuldskalabillede…","Afbryd",0,0,self.owner)
        self.progress.setWindowTitle(PLUGIN_NAME)
        self.progress.setWindowModality(enum(Qt,"WindowModality","NonModal"))
        self.progress.setAutoClose(False);self.progress.setAutoReset(False)
        self.progress.setMinimumDuration(0)
        self.progress.canceled.connect(self.cancel)
        req=QNetworkRequest(QUrl(url))
        req.setRawHeader(b"User-Agent",b"KB-Kortpanel-QGIS/0.1.2 (selected full image)")
        req.setRawHeader(b"Accept",b"image/jpeg")
        try:
            req.setAttribute(enum(QNetworkRequest,"Attribute","RedirectPolicyAttribute"),
                             enum(QNetworkRequest,"RedirectPolicy","SameOriginRedirectPolicy"))
        except AttributeError:pass
        if hasattr(req,"setTransferTimeout"):req.setTransferTimeout(120000)
        try:
            reply=self.manager.get(req)
        except Exception as exc:
            self.problem=str(exc);self.complete(False);return
        self.reply=reply
        reply.setReadBufferSize(1024*1024)
        reply.readyRead.connect(self.drain)
        reply.downloadProgress.connect(self.on_progress)
        reply.finished.connect(self.finished)
        self.owner.update_buttons()
        self.progress.show()
    def drain(self):
        if not self.reply or not self.output or self.problem or self.cancelled:return
        try:
            data=bytes(self.reply.readAll())
            if self.written+len(data)>self.MAX_BYTES:
                self.problem="Billedet overskrider grænsen på 1 GB."
                self.reply.abort();return
            self.output.write(data)
            self.written+=len(data)
        except OSError as exc:
            self.problem=str(exc)
            self.reply.abort()
    def on_progress(self,received,total):
        if self.reply is None or self.progress is None:return
        if total>self.MAX_BYTES:
            self.problem="Billedet overskrider grænsen på 1 GB."
            self.reply.abort();return
        if total>0:
            self.progress.setRange(0,1000)
            self.progress.setValue(min(1000,int(1000*received/total)))
            self.progress.setLabelText(f"Henter fuldskalabillede… {received/1024**2:.1f} / {total/1024**2:.1f} MB")
        else:
            self.progress.setLabelText(f"Henter fuldskalabillede… {received/1024**2:.1f} MB")
    def cancel(self):
        if self.reply is not None:
            self.cancelled=True
            self.reply.abort()
    def finished(self):
        reply=self.reply
        if reply is None:return
        self.drain()
        # Aborting during drain may synchronously emit finished.
        if self.reply is not reply:return
        ok=not self.problem and not self.cancelled and reply.error()==enum(QNetworkReply,"NetworkError","NoError")
        if not ok and not self.problem and not self.cancelled:self.problem=reply.errorString()
        self.complete(ok)
    def complete(self,ok):
        reply=self.reply;self.reply=None
        if reply:reply.deleteLater()
        if self.output:
            try:self.output.close()
            except OSError as exc:
                ok=False;self.problem=str(exc)
            self.output=None
        path=self.path;self.path=None
        if self.progress:
            self.progress.blockSignals(True);self.progress.close();self.progress.deleteLater();self.progress=None
        if ok and path:
            try:
                # Reject an HTML error page masquerading as a successful download.
                with path.open("rb") as f:ok=f.read(3)==b"\xff\xd8\xff"
                if not ok:self.problem="KB returnerede ikke et gyldigt JPEG-billede."
            except OSError as exc:ok=False;self.problem=str(exc)
        if not ok and path:
            try:path.unlink(missing_ok=True)
            except OSError:pass
        owner=self.owner
        if owner:
            owner.update_buttons()
            if ok and path:
                self.ready[self.url]=path
                self.open_file(path)
            elif not self.cancelled:
                QMessageBox.warning(owner,"Kunne ikke hente billede",self.problem or "Billedet kunne ikke hentes.")
    def open_file(self,path):
        if not QDesktopServices.openUrl(QUrl.fromLocalFile(str(path))) and self.owner:
            QMessageBox.warning(self.owner,"Billedfremviser","Billedet er hentet, men kunne ikke åbnes automatisk.\n"+str(path))
    def stop(self):
        self.owner=None
        if self.reply is not None:
            self.cancelled=True
            self.reply.abort()
            if self.reply is not None:self.complete(False)

class KBDock(QDockWidget):
    def __init__(self,iface):
        super().__init__(PLUGIN_NAME,iface.mainWindow())
        self.setObjectName("KBKortAtlasDock")
        self.iface=iface;self.canvas=iface.mapCanvas();self.settings=QSettings()
        self.cards=[];self.info={};self.points={};self.crs_key=None;self.loaded=False
        content=QWidget();layout=QVBoxLayout(content);layout.setContentsMargins(8,8,8,8);layout.setSpacing(6)
        top=QHBoxLayout();self.search=QLineEdit();self.search.setPlaceholderText("Søg kort…");self.search.setClearButtonEnabled(True)
        self.open_data=QPushButton("Data…");self.open_data.setToolTip("Katalog, distribution og datakilder")
        top.addWidget(self.search,1);top.addWidget(self.open_data);layout.addLayout(top)
        self.sort=QComboBox()
        for label,key in [("Sortér: Relevans",("relevance",False)),("Udgivelsesdato – ældste først",("date",False)),
                          ("Udgivelsesdato – nyeste først",("date",True)),("Titel – A–Å",("title",False)),
                          ("Titel – Å–A",("title",True)),("Målestok – detaljerede først",("scale",False)),
                          ("Målestok – oversigtskort først",("scale",True))]:
            self.sort.addItem(label,key)
        layout.addWidget(self.sort)
        self.counter=QLabel("Ingen data indlæst");self.counter.setWordWrap(True);layout.addWidget(self.counter)
        self.list=QListView();self.list.setSelectionMode(SINGLE);self.list.setVerticalScrollMode(SCROLL_PIXEL)
        self.list.setUniformItemSizes(False);self.list.setSpacing(0)
        self.list.setResizeMode(enum(QListView,"ResizeMode","Adjust"))
        self.list.setHorizontalScrollBarPolicy(enum(Qt,"ScrollBarPolicy","ScrollBarAlwaysOff"))
        self.list.setLayoutMode(enum(QListView,"LayoutMode","Batched"));self.list.setBatchSize(200)
        self.model=MapModel(self.list);self.list.setModel(self.model)
        self.thumbs=ThumbnailStore(self);self.delegate=CardDelegate(self);self.list.setItemDelegate(self.delegate)
        layout.addWidget(self.list,1)
        actions=QHBoxLayout()
        self.open_card=QPushButton("Åbn hos KB");self.open_card.setEnabled(False);actions.addWidget(self.open_card)
        self.open_image=QPushButton("Åbn billede");self.open_image.setEnabled(False)
        self.open_image.setToolTip("Hent fuldskalabilledet og åbn i systemets billedfremviser")
        actions.addWidget(self.open_image);layout.addLayout(actions)
        self.full_images=FullImageDownload(self)
        self.setWidget(content);self.setMinimumWidth(235)
        self.refresh_timer=QTimer(self);self.refresh_timer.setSingleShot(True);self.refresh_timer.timeout.connect(self.refresh)
        self.thumb_timer=QTimer(self);self.thumb_timer.setSingleShot(True);self.thumb_timer.timeout.connect(self.fetch_visible)
        self.search.textChanged.connect(self.schedule);self.sort.currentIndexChanged.connect(self.schedule)
        self.data_menu=QMenu(self.open_data)
        self.export_action=self.data_menu.addAction("Eksportér samlet katalog…",self.export_catalog)
        self.package_action=self.data_menu.addAction("Byg pluginpakke med data…",self.export_package)
        self.data_menu.addSeparator()
        self.data_menu.addAction("Datakilder og kreditering",self.show_sources)
        self.export_action.setEnabled(False);self.package_action.setEnabled(False)
        self.open_data.setMenu(self.data_menu)
        self.open_image.clicked.connect(self.open_full_image)
        self.open_card.clicked.connect(self.open_current);self.list.doubleClicked.connect(self.open_index)
        self.list.selectionModel().selectionChanged.connect(self.update_buttons)
        self.list.selectionModel().currentChanged.connect(self.update_buttons)
        self.list.verticalScrollBar().valueChanged.connect(lambda *_:self.thumb_timer.start(120))
        self.visibilityChanged.connect(self.on_visibility)
        self.canvas.extentsChanged.connect(self.schedule)
        self.canvas.scaleChanged.connect(self.schedule)
        QTimer.singleShot(0,self.restore)
    def restore(self):
        paths=[str(self.settings.value(PREFIX+k,"") or "") for k in ("catalog","base","review")]
        mode=str(self.settings.value(PREFIX+"data_mode","") or "")
        external=str(self.settings.value(PREFIX+"packed_catalog","") or "")
        bundled=Path(__file__).with_name(FILE_NAME)
        options=[]
        if mode=="packed" and external:options.append(("packed",external))
        if mode=="files" and paths[0] and paths[1]:options.append(("files",paths))
        if bundled.is_file():options.append(("packed",str(bundled)))
        if mode!="files" and paths[0] and paths[1]:options.append(("files",paths))
        for kind,data in options:
            try:
                if kind=="packed":self.load_packed(data)
                else:self.load(*data)
                break
            except (ValueError,OSError,TypeError,KeyError,EOFError):
                continue
        if not self.loaded and options:self.counter.setText("Kataloget kunne ikke indlæses.")
        self.schedule()
    def choose_data(self):
        dialog=DataDialog(self,self.settings)
        fn=getattr(dialog,"exec",None) or dialog.exec_
        if fn()!=enum(QDialog,"DialogCode","Accepted"):return
        paths=dialog.paths()
        if not paths[0] or not paths[1]:
            QMessageBox.warning(self,"KB-data","Vælg både katalogfil og matchmappe.");return
        try:self.load(*paths)
        except (ValueError,OSError,TypeError,KeyError) as exc:
            QMessageBox.warning(self,"KB-data",str(exc));return
        for k,v in zip(("catalog","base","review"),paths):self.settings.setValue(PREFIX+k,v)
        self.settings.setValue(PREFIX+"data_mode","files")
    def load(self,catalog,base,review):
        cards,info=read_catalog(catalog,base,review or None)
        self.set_cards(cards,info)
    def load_packed(self,path):
        cards,info=read_catalog_pack(path)
        self.set_cards(cards,info)
    def choose_packed(self):
        path,_=QFileDialog.getOpenFileName(self,"Vælg samlet katalog",str(self.settings.value(PREFIX+"packed_catalog","") or ""),"Komprimeret katalog (*.json.gz)")
        if not path:return
        try:self.load_packed(path)
        except (ValueError,OSError,TypeError,KeyError,EOFError) as exc:
            QMessageBox.warning(self,"KB-data",str(exc));return
        self.settings.setValue(PREFIX+"packed_catalog",path);self.settings.setValue(PREFIX+"data_mode","packed")
    def set_cards(self,cards,info):
        self.cards,self.info=cards,info;self.points={};self.crs_key=None;self.loaded=True
        self.model.replace([]);self.update_buttons()
        self.export_action.setEnabled(bool(cards));self.package_action.setEnabled(bool(cards))
        self.open_data.setToolTip((f"{len(cards):,} kort med referencer; {info['with_scale']:,} af {info['catalogue']:,} katalogposter har en læsbar målestok." +
            (f" {info['unknown_ids']:,} referencepunkter havde ikke et KB-id i det valgte katalog." if info["unknown_ids"] else "") +
            (" Ingen fil med grove landereferencer i matchmappen." if not info["has_countries"] else "")).replace(",","."))
        self.schedule()
    def export_catalog(self):
        path,_=QFileDialog.getSaveFileName(self,"Eksportér samlet katalog",FILE_NAME,"Komprimeret katalog (*.json.gz)")
        if not path:return
        if not path.lower().endswith(".json.gz"):path+=".json.gz"
        try:
            size=write_catalog(path,self.cards,self.info)
            QMessageBox.information(self,"Katalog gemt",f"{len(self.cards)} kort · {size/1024**2:.2f} MB\n"+path)
        except (ValueError,OSError,TypeError) as exc:QMessageBox.warning(self,"Eksport mislykkedes",str(exc))
    def export_package(self):
        if not self.cards:return
        path,_=QFileDialog.getSaveFileName(self,"Byg selvstændig pluginpakke","Kongelige_Bibliotek_Kort_Atlas_0.1.2_med_data.zip","QGIS plugin (*.zip)")
        if not path:return
        if not path.lower().endswith(".zip"):path+=".zip"
        try:
            size=write_plugin_pack(path,self.cards,self.info)
            QMessageBox.information(self,"Testpakke gemt",f"{len(self.cards)} kort · {size/1024**2:.2f} MB\n"+path+
                "\n\nData er med i ZIP-filen. Tjek datakilder og brugsrettigheder før offentlig udgivelse.")
        except (ValueError,OSError,TypeError) as exc:QMessageBox.warning(self,"Eksport mislykkedes",str(exc))
    def show_sources(self):
        box=QMessageBox(self);box.setWindowTitle("Datakilder og kreditering")
        box.setTextFormat(enum(Qt,"TextFormat","PlainText"))
        box.setText(Path(__file__).with_name("DATA_SOURCES.txt").read_text(encoding="utf-8"))
        (getattr(box,"exec",None) or box.exec_)()
    def on_visibility(self,visible):
        if visible:self.schedule()
        else:self.thumb_timer.stop()
    def schedule(self,*args):
        if self.isVisible():self.refresh_timer.start(220)
    def refresh(self):
        if not self.isVisible():return
        s=self.canvas.scale()
        if not math.isfinite(s) or s<=0:return
        query=self.search.text().strip()
        if not self.loaded:return
        settings=self.canvas.mapSettings();crs=settings.destinationCrs()
        key=crs.toWkt()
        if self.crs_key!=key:
            transform=QgsCoordinateTransform(QgsCoordinateReferenceSystem("EPSG:4326"),crs,QgsProject.instance())
            self.points={}
            for r in self.cards:
                for ref in r.refs:
                    xy=(ref.lon,ref.lat)
                    if xy in self.points:continue
                    try:
                        point=transform.transform(QgsPointXY(*xy))
                        self.points[xy]=point if math.isfinite(point.x()) and math.isfinite(point.y()) else None
                    except Exception:self.points[xy]=None
            self.crs_key=key
        px=settings.mapToPixel();size=settings.outputSize()
        positions={}
        def screen(ref):
            xy=(ref.lon,ref.lat)
            if xy not in positions:
                p=self.points.get(xy)
                if p is None:positions[xy]=None
                else:
                    point=px.transform(p.x(),p.y());positions[xy]=(point.x(),point.y())
            return positions[xy]
        def inside(ref):
            p=screen(ref)
            return p is not None and in_expanded_view(p[0],p[1],size.width(),size.height(),bool(query))
        def distance(ref):
            p=screen(ref)
            return (p[0]-size.width()/2)**2+(p[1]-size.height()/2)**2 if p else float("inf")
        rows=select(self.cards,inside,s,query,"auto",True,distance)
        order,descending=self.sort.currentData()
        rows=sort_results(rows,order,descending)
        current=self.list.currentIndex()
        prev=self.model.rows[current.row()][0].id if current.isValid() and current.row()<len(self.model.rows) else None
        if [(r.id,ref) for r,ref in rows]!=[(r.id,ref) for r,ref in self.model.rows]:
            self.model.replace(rows)
            if prev:
                for i,(r,ref) in enumerate(rows):
                    if r.id==prev:self.list.setCurrentIndex(self.model.index(i,0));break
        self.update_buttons()
        self.counter.setText(f"{len(rows)} resultater")
        self.thumb_timer.start(160)
    def fetch_visible(self):
        if not self.isVisible() or not self.model.rows:return
        view=self.list.viewport()
        start=self.list.indexAt(QPoint(6,1))
        if not start.isValid():
            # A batched layout or a resize may not yet have laid out the rows.
            if self.list.verticalScrollBar().value()==0:
                row=0
            else:
                start=self.list.indexAt(QPoint(6,min(10,view.height()-1)))
                if not start.isValid():return
                row=start.row()
        else:row=start.row()
        for i in range(row,min(len(self.model.rows),row+max(2,view.height()//100+2))):
            if len(self.thumbs.pending)>=2:break
            rect=self.list.visualRect(self.model.index(i,0))
            if rect.isValid() and rect.top()>view.height()+100:break
            self.thumbs.request(kb_thumb(self.model.rows[i][0].thumbnail))
    def selected_card(self):
        index=self.list.currentIndex()
        return self.model.rows[index.row()][0] if index.isValid() and 0<=index.row()<len(self.model.rows) else None
    def update_buttons(self,*args):
        card=self.selected_card()
        self.open_card.setEnabled(card is not None)
        self.open_image.setEnabled(bool(card and full_image_url(card) and not self.full_images.busy()))
    def open_full_image(self):
        card=self.selected_card()
        if not card:return
        url=full_image_url(card)
        if not url:return
        if not free_rights(card.rights):
            box=QMessageBox(self)
            box.setWindowTitle("Ophavsret")
            box.setIcon(enum(QMessageBox,"Icon","Warning"))
            box.setTextFormat(enum(Qt,"TextFormat","PlainText"))
            box.setText("KB's oplysninger om ophavsret:\n\n"+(card.rights or "Ikke angivet"))
            box.setInformativeText("Vil du fortsætte med at hente fuldskalabilledet?")
            yes=enum(QMessageBox,"StandardButton","Yes")
            no=enum(QMessageBox,"StandardButton","No")
            box.setStandardButtons(yes|no);box.setDefaultButton(no)
            box.button(yes).setText("Fortsæt");box.button(no).setText("Annuller")
            if (getattr(box,"exec",None) or box.exec_)()!=yes:return
        self.full_images.start(card,url)
    def open_current(self):
        self.open_index(self.list.currentIndex())
    def open_index(self,index):
        if index.isValid() and 0<=index.row()<len(self.model.rows):
            card,_=self.model.rows[index.row()]
            QDesktopServices.openUrl(QUrl(kb_link(card.url,card.id)))
    def shutdown(self):
        self.refresh_timer.stop();self.thumb_timer.stop();self.thumbs.stop();self.full_images.stop()
        try:self.canvas.extentsChanged.disconnect(self.schedule);self.canvas.scaleChanged.disconnect(self.schedule)
        except (TypeError,RuntimeError):pass

class KBPlugin:
    def __init__(self,iface):
        self.iface=iface;self.dock=None;self.action=None
    def initGui(self):
        icon_path=Path(__file__).with_name("icon.png")
        if not icon_path.is_file():
            icon_path=Path(__file__).with_name("icon.svg")
        self.action=QAction(QIcon(str(icon_path)),PLUGIN_NAME,self.iface.mainWindow())
        self.action.triggered.connect(self.show)
        self.iface.addToolBarIcon(self.action)
        self.iface.addPluginToMenu(PLUGIN_NAME,self.action)
    def show(self):
        if self.dock is None:
            self.dock=KBDock(self.iface);self.iface.addDockWidget(RIGHT_DOCK,self.dock)
        self.dock.show();self.dock.raise_();self.dock.schedule()
    def unload(self):
        if self.dock:
            self.dock.shutdown();self.iface.removeDockWidget(self.dock);self.dock.deleteLater();self.dock=None
        if self.action:
            self.iface.removeToolBarIcon(self.action);self.iface.removePluginMenu(PLUGIN_NAME,self.action)
            self.action.deleteLater();self.action=None
