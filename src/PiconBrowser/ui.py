from twisted.internet import reactor
from twisted.internet.defer import Deferred
from twisted.web.client import Agent, BrowserLikeRedirectAgent
from twisted.web.http_headers import Headers

from Components.ActionMap import HelpableActionMap
from Components.config import config
from Components.Label import Label
from Components.Pixmap import Pixmap
from Components.Sources.StaticText import StaticText
from Screens.LocationBox import LocationBox
from Screens.Screen import Screen
from Screens.Setup import Setup

from . import _, PluginLanguageDomain
from .plugin import PLUGIN_NAME, PiconBrowser, REPOS
from .sync import PiconFileSaver

# The repos don't publish a dedicated preview image, so a channel picon that's present in
# every repo is used as a style sample instead.
PREVIEW_IMAGE_NAME = "prosieben.png"
PREVIEW_TMP_PATH = "/tmp/piconbrowser_preview.png"


class PiconBrowserSetup(Setup):
	def __init__(self, session):
		# The language domain without a keyword: updatepot.sh searches the sources for its assignment.
		Setup.__init__(self, session, "PiconBrowser", "Extensions/PiconBrowser", PluginLanguageDomain)
		self["key_blue"] = StaticText(_("Sync now"))
		self["infoActions"] = HelpableActionMap(self, ["InfoActions"], {
			"info": (self.showPreview, _("Show a preview image for each picon repo")),
		}, prio=0)
		self["colorActions"] = HelpableActionMap(self, ["ColorActions"], {
			"blue": (self.startManualSync, _("Start a manual picon sync now")),
		}, prio=0)

	def keySave(self):
		config.plugins.PiconBrowser.save()
		Setup.keySave(self)

	def showPreview(self):
		self.session.open(PiconBrowserPreview)

	def startManualSync(self):
		if not PiconBrowser.getInstance(self.session).download():
			self.session.showError(_("A picon sync is already running."))
		else:
			self.session.showInfo(_("Picon sync started in the background."))

	def keySelect(self):
		if self.getCurrentItem() is config.picon.set0.path:
			self.openLocationBox()
		else:
			Setup.keySelect(self)

	def openLocationBox(self):
		def callback(path):
			if path is not None:
				config.picon.set0.path.value = path
			self["config"].invalidateCurrent()

		self.session.openWithCallback(
			callback,
			LocationBox,
			windowTitle=_("Select Picon Directory"),
			text=_("What do you want to set as the picon location?"),
			currDir=config.picon.set0.path.value or "/usr/share/enigma2/picon/",
			bookmarks=config.picon.allowedPaths,
			editDir=True,
		)


class PiconBrowserPreview(Screen):
	skin = """
	<screen name="PiconBrowserPreview" position="center,center" size="720,540" title="Picon Preview">
		<widget name="preview" position="10,10" size="700,470" alphatest="blend" />
		<widget name="label" position="10,490" size="700,40" font="Regular;22" halign="center" valign="center" />
	</screen>"""

	def __init__(self, session):
		Screen.__init__(self, session)
		self.repoNames = list(REPOS)
		self.index = 0
		self["preview"] = Pixmap()
		self["label"] = Label()
		self["actions"] = HelpableActionMap(self, ["DirectionActions", "OkCancelActions"], {
			"left": (self.showPrevious, _("Show the previous repo's preview")),
			"right": (self.showNext, _("Show the next repo's preview")),
			"cancel": (self.close, _("Close the preview")),
			"ok": (self.close, _("Close the preview")),
		}, prio=0)
		self.onLayoutFinish.append(self.showCurrent)

	def showPrevious(self):
		self.index = (self.index - 1) % len(self.repoNames)
		self.showCurrent()

	def showNext(self):
		self.index = (self.index + 1) % len(self.repoNames)
		self.showCurrent()

	def showCurrent(self):
		name = self.repoNames[self.index]
		self["label"].setText(name)
		if not PREVIEW_IMAGE_NAME:
			return
		url = f"{REPOS[name]}/{PREVIEW_IMAGE_NAME}"
		agent = BrowserLikeRedirectAgent(Agent(reactor))
		deferred = agent.request(b"GET", url.encode("utf-8"), Headers({"user-agent": ["PiconBrowser"]}))
		deferred.addCallback(self._gotResponse).addErrback(self._downloadFailed)

	def _gotResponse(self, response):
		if response.code != 200:
			print(f"[{PLUGIN_NAME}] preview not available: HTTP {response.code}")
			return
		finished = Deferred()
		response.deliverBody(PiconFileSaver(finished, PREVIEW_TMP_PATH))
		finished.addCallback(self._showImage)

	def _showImage(self, _result):
		self["preview"].instance.setPixmapFromFile(PREVIEW_TMP_PATH)
		self["preview"].instance.setScale(1)

	def _downloadFailed(self, failure):
		print(f"[{PLUGIN_NAME}] preview download failed: {failure}")
