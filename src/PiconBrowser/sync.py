from hashlib import md5
from os import remove, symlink
from os.path import exists, islink, join

from twisted.internet import reactor
from twisted.internet.defer import Deferred, inlineCallbacks
from twisted.internet.protocol import Protocol
from twisted.web.client import Agent, BrowserLikeRedirectAgent, ResponseDone, readBody
from twisted.web.http_headers import Headers

from .BouquetParser import getChannelKey, getCleanFileName
from .plugin import PLUGIN_NAME


class PiconFileSaver(Protocol):
	"""Writes a response body straight to a local file as it arrives."""

	def __init__(self, finished, path):
		self.finished = finished
		self.file = open(path, "wb")

	def dataReceived(self, data):
		self.file.write(data)

	def connectionLost(self, reason):
		self.file.close()
		if reason.check(ResponseDone):
			self.finished.callback(None)
		else:
			self.finished.errback(reason)


class PiconSync:
	"""Syncs the PNGs published on a PiconBrowser GitHub Pages repo into a local directory."""

	def __init__(self, repoUrl, localPath, serviceList):
		self.repoUrl = repoUrl.rstrip("/")
		self.localPath = localPath
		self.serviceList = serviceList
		self.agent = BrowserLikeRedirectAgent(Agent(reactor))

	@inlineCallbacks
	def run(self):
		remoteMd5 = yield self._fetchMd5(f"{self.repoUrl}/info/files.md5")
		print(f"[{PLUGIN_NAME}] {len(remoteMd5)} entrie(s) in {self.repoUrl}/info/files.md5")
		remoteMap = yield self._fetchMap(f"{self.repoUrl}/info/files.map")
		print(f"[{PLUGIN_NAME}] {len(remoteMap)} entrie(s) in {self.repoUrl}/info/files.map")
		srefMap = yield self._fetchSrefMap(f"{self.repoUrl}/info/srefs.map")
		print(f"[{PLUGIN_NAME}] {len(srefMap)} entrie(s) in {self.repoUrl}/info/srefs.map")

		neededReal, neededAliases, missingChannels = self._determineNeededPicons(remoteMd5, remoteMap, srefMap)
		print(f"[{PLUGIN_NAME}] {len(neededReal)} real picon(s), {len(neededAliases)} alias(es), {len(missingChannels)} missing")

		existing = {name for name in neededReal if exists(join(self.localPath, name))}
		missing = neededReal - existing
		print(f"[{PLUGIN_NAME}] downloading {len(missing)} missing picon(s)")
		for name in missing:
			yield self._downloadPicon(name)

		localMd5 = self._localMd5(existing)
		changed = {name for name in existing if localMd5.get(name) != remoteMd5.get(name)}
		for name in changed:
			yield self._downloadPicon(name)

		for target, source in neededAliases.items():
			yield self._createSymlink(source, target)

		self._writeMissingReport(missingChannels)

		return len(missing), len(changed), len(missingChannels)

	def _determineNeededPicons(self, remoteMd5, remoteMap, srefMap):
		# The local picon is always saved under the service reference (sref) name, since
		# that's what enigma2 looks up. The actual file on git is named after the channel
		# name, mapped via files.map - or, if not listed there, named after the channel
		# name directly. files.md5 lists every real png that is actually available.
		# srefs.map entries take precedence. They may be a sref prefix, the longest match wins.
		# Lookup uses the same fallbacks as Components/Renderer/Picon.py.
		def getSrefLogo(srefKey):
			fields = srefKey.split("_")
			candidates = [srefKey]
			if len(fields) == 10:
				if not fields[6].endswith("0000"):
					fields[6] = f"{fields[6][:-4]}0000"
					candidates.append("_".join(fields))
				if fields[0] != "1":
					fields[0] = "1"
					candidates.append("_".join(fields))
				if fields[2] != "1":
					fields[2] = "1"
					candidates.append("_".join(fields))
			logo = next((srefMap[x] for x in candidates if x in srefMap), None)
			if not logo:
				logo = next((srefMap[x] for x in srefPrefixes if srefKey.startswith(f"{x}_")), None)
			return logo

		srefPrefixes = sorted([x for x in srefMap if x.count("_") < 9], key=len, reverse=True)
		neededAliases = {}
		missingChannels = []
		for service in self.serviceList:
			sref = getChannelKey(service)
			if not sref:
				continue
			logo = getSrefLogo(sref.upper())
			if logo and f"{logo}.png" in remoteMd5:
				neededAliases[f"{sref}.png"] = f"{logo}.png"
				continue
			serviceName = service.getServiceName().replace("\x80", "").replace("\x86", "").replace("\x87", "")
			if not serviceName.strip():
				continue
			cleanName = getCleanFileName(service.getServiceName())
			channelName = f"{cleanName}.png"
			realName = f"{remoteMap.get(cleanName, cleanName)}.png"
			if realName in remoteMd5:
				neededAliases[f"{sref}.png"] = realName
			else:
				missingChannels.append((serviceName, channelName, sref))

		neededReal = set(neededAliases.values())
		return neededReal, neededAliases, missingChannels

	def _writeMissingReport(self, missingChannels):
		# Same repo content is shared by every picon size/theme variant, so this list
		# only reflects what the source actually provides - not a flaw of this one repo.
		with open(join(self.localPath, "missing_picons.txt"), "w") as f:
			for serviceName, channelName, sref in sorted(set(missingChannels)):
				f.write(f"{serviceName};{channelName};{sref}\n")

	@inlineCallbacks
	def _fetchMd5(self, url):
		result = {}
		text = yield self._fetchText(url)
		for line in text.splitlines():
			parts = line.split(None, 1)
			if len(parts) == 2:
				checksum, name = parts
				result[name.lstrip("*")] = checksum
		return result

	@inlineCallbacks
	def _fetchMap(self, url):
		result = {}
		text = yield self._fetchText(url)
		for line in text.splitlines():
			parts = line.split("=", 1)
			if len(parts) == 2:
				target, source = parts
				result[target] = source
		return result

	@inlineCallbacks
	def _fetchSrefMap(self, url):
		# Optional file, a missing or broken one must not stop the sync.
		try:
			result = yield self._fetchMap(url)
		except Exception as err:
			print(f"[{PLUGIN_NAME}] {url} not available: {err}")
			result = {}
		return {x.strip().upper(): y.strip() for x, y in result.items() if not x.startswith("#")}

	@inlineCallbacks
	def _fetchText(self, url):
		response = yield self._request(url)
		body = yield readBody(response)
		return body.decode("utf-8")

	def _localMd5(self, names):
		result = {}
		for name in names:
			try:
				with open(join(self.localPath, name), "rb") as f:
					result[name] = md5(f.read()).hexdigest()
			except OSError:
				pass
		return result

	@inlineCallbacks
	def _downloadPicon(self, name):
		response = yield self._request(f"{self.repoUrl}/{name}")
		finished = Deferred()
		response.deliverBody(PiconFileSaver(finished, join(self.localPath, name)))
		yield finished

	@inlineCallbacks
	def _createSymlink(self, source, target):
		sourcePath = join(self.localPath, source)
		targetPath = join(self.localPath, target)
		if not exists(sourcePath):
			yield self._downloadPicon(source)
		if islink(targetPath) or exists(targetPath):
			remove(targetPath)
		symlink(source, targetPath)

	@inlineCallbacks
	def _request(self, url):
		response = yield self.agent.request(b"GET", url.encode("utf-8"), Headers({"user-agent": ["PiconBrowser"]}))
		if response.code != 200:
			raise ValueError(f"GET {url} failed with status {response.code}")
		return response
