from os import makedirs

from twisted.internet.defer import inlineCallbacks
from twisted.internet.threads import deferToThread

from Components.config import config, ConfigSelection, ConfigSubsection, ConfigYesNo
from Plugins.Plugin import PluginDescriptor
from Tools.Directories import resolveFilename, SCOPE_CURRENT_PLUGIN

from . import _

# ui.py, sync.py and BouquetParser.py are imported when they are needed: enigma2 loads this file at every start.

PLUGIN_NAME = "PiconBrowser"
BOUQUET_PATH = "/etc/enigma2"
MAX_SETS = 4
SCHEDULER_TIMER_KEY = "PiconBrowserSync"

# GitHub Pages base URL of every available picon repo. More may be added later.
REPOS = {
	"100-light-transparent": "https://piconbrowser.github.io/100-light-transparent",
	"100-dark-transparent": "https://piconbrowser.github.io/100-dark-transparent",
	"100-dark-blue": "https://piconbrowser.github.io/100-dark-blue",
	"220-light-transparent": "https://piconbrowser.github.io/220-light-transparent",
	"220-dark-transparent": "https://piconbrowser.github.io/220-dark-transparent",
	"220-dark-blue": "https://piconbrowser.github.io/220-dark-blue",
	"400-light-transparent": "https://piconbrowser.github.io/400-light-transparent",
	"400-dark-transparent": "https://piconbrowser.github.io/400-dark-transparent",
	"400-dark-blue": "https://piconbrowser.github.io/400-dark-blue",
}

config.plugins.PiconBrowser = ConfigSubsection()
# Read-only placeholder (single blank choice) for the setup entry that explains the
# Scheduler needs a task to run the sync - Setup's addItem() drops ConfigNothing items.
config.plugins.PiconBrowser.schedulerInfo = ConfigSelection(default="", choices=[("", "")])
config.plugins.PiconBrowser.excludeIptv = ConfigYesNo(default=True)
config.plugins.PiconBrowser.excludeRadio = ConfigYesNo(default=False)
for index in range(MAX_SETS):
	section = ConfigSubsection()
	section.repo = ConfigSelection(default="220-light-transparent", choices=[(name, name) for name in REPOS])
	setattr(config.plugins.PiconBrowser, f"sets{index}", section)


def getActivePiconPaths():
	# Picon target directories are owned by the core Picon settings (config.picon), not by
	# this plugin - it only picks a repo per path that's actually in use for rendering.
	paths = [config.picon.set0.path.value]
	if config.picon.mode.value == 1:
		for index in range(1, MAX_SETS):
			path = getattr(config.picon, f"set{index}").path.value
			if path:
				paths.append(path)
	return paths


class PiconBrowser:
	instance = None

	@classmethod
	def getInstance(cls, session):
		# SESSIONSTART is not repeated when the plugin is installed in a running GUI.
		if cls.instance is None:
			cls(session)
		return cls.instance

	def __init__(self, session):
		self.session = session
		self._runningSync = None
		from Scheduler import addFunctionTimer
		addFunctionTimer(SCHEDULER_TIMER_KEY, _("Picon Browser Sync"), self._schedulerRun, self._schedulerCancel, useOwnThread=True)
		PiconBrowser.instance = self

	def stop(self):
		self._schedulerCancel()

	def download(self):
		if self._runningSync and not self._runningSync.called:
			return None
		self._runningSync = self._syncAll()
		self._runningSync.addCallback(self._downloadDone).addErrback(self._downloadFailed)
		return self._runningSync

	def _schedulerRun(self, callback, timerEntry):
		deferred = self.download()
		if deferred:
			deferred.addCallbacks(lambda _: callback(True), lambda _: callback(False))
		else:
			callback(False)

	def _schedulerCancel(self):
		if self._runningSync and not self._runningSync.called:
			self._runningSync.cancel()

	@inlineCallbacks
	def _syncAll(self):
		from .BouquetParser import BouquetParser  # Only needed for a sync.
		from .sync import PiconSync
		results = []
		paths = getActivePiconPaths()
		print(f"[{PLUGIN_NAME}] sync starting for {len(paths)} path(s)")
		if not paths:
			return results
		serviceList = yield deferToThread(lambda: BouquetParser(BOUQUET_PATH).getServiceList())
		print(f"[{PLUGIN_NAME}] {len(serviceList)} channel(s) found in bouquets")
		for index, path in enumerate(paths):
			try:
				makedirs(path, exist_ok=True)
			except OSError as err:
				print(f"[{PLUGIN_NAME}] skipping path, can't create {path}: {err}")
				continue
			repo = getattr(config.plugins.PiconBrowser, f"sets{index}").repo.value
			print(f"[{PLUGIN_NAME}] syncing repo '{repo}' into '{path}'")
			sync = PiconSync(REPOS[repo], path, serviceList)
			result = yield sync.run()
			results.append(result)
		return results

	def _downloadDone(self, results):
		for missing, changed, notFound in results:
			print(f"[{PLUGIN_NAME}] sync done: {missing} downloaded, {changed} updated, {notFound} not found")

	def _downloadFailed(self, failure):
		print(f"[{PLUGIN_NAME}] sync failed: {failure}")

	def openSetup(self):
		from .ui import PiconBrowserSetup  # Only needed when the setup is opened.
		self.session.openWithCallback(self._setupClosed, PiconBrowserSetup)

	def _setupClosed(self, *args):  # Setup returns True when all menus are closed (long EXIT).
		pass

	def shutdown(self):
		self.stop()
		from Scheduler import functionTimers
		functionTimers.remove(SCHEDULER_TIMER_KEY)
		PiconBrowser.instance = None


def autostart(reason, session=None, **kwargs):
	if reason == 0 and session is not None:
		PiconBrowser.getInstance(session)
	elif reason == 1:
		if PiconBrowser.instance:
			PiconBrowser.instance.shutdown()


def main(session, **kwargs):
	PiconBrowser.getInstance(session).openSetup()


def Plugins(**kwargs):
	return [
		PluginDescriptor(
			name=PLUGIN_NAME,
			description=_("Downloads picons for the channels of your bouquets and keeps them up to date"),
			icon=resolveFilename(SCOPE_CURRENT_PLUGIN, "Extensions/PiconBrowser/plugin.png"),
			where=PluginDescriptor.WHERE_PLUGINMENU,
			fnc=main,
		),
		PluginDescriptor(
			where=PluginDescriptor.WHERE_SESSIONSTART,
			fnc=autostart,
		),
	]
