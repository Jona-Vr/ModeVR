"""ModeVR 1.0 beta 1 | Windows 11 x64, Quest 3, SteamVR, Half-Life Alyx.
Local community edition. Start with ModeVR.cmd. No external Python packages.
"""
import ctypes as ct
from ctypes import wintypes as wt
from contextlib import contextmanager, ExitStack
from datetime import datetime, timedelta
import hashlib
import tempfile
import json
import logging
import mmap
import msvcrt
import os
from pathlib import Path
import queue
import re
import struct
import subprocess
import sys
import threading
import time
import uuid
import winreg

ROOT = Path(os.environ["LOCALAPPDATA"]) / "ModeVR-Community"
OPTIONS = set()  # Optional modules are off unless explicitly selected in the launcher.
MODEL = "Sword 16 HX B14VGKG"
SOURCE = Path(__file__).resolve().with_name("CoolerBoost.cs")
MSI_ROOT = Path(r"C:\Program Files (x86)\MSI\MSI Center")
COMPILER = Path(os.environ["SystemRoot"]) / "Microsoft.NET/Framework/v4.0.30319/csc.exe"
SOURCE_HASH = "1fe99ac153b30121e348477f995d6387cd580bed789359af516a0bd5b91b6d6b"
VERSION = "1.0 beta 1"


def steam_dir():
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam") as key:
            candidate = Path(winreg.QueryValueEx(key, "SteamPath")[0])
            if candidate.is_absolute() and len(candidate.drive) == 2 and (candidate / "steam.exe").is_file():
                return candidate
    except (OSError, ValueError, TypeError):
        pass
    return Path(os.environ["ProgramFiles(x86)"]) / "Steam"


def game_path(base, relative):
    # Only normal Steam library entries with a local drive letter are accepted.
    initial = base / "steamapps/common" / relative
    if initial.is_file():
        return initial
    try:
        config = (base / "steamapps/libraryfolders.vdf").read_text(encoding="utf-8-sig")
        for raw in re.findall(r'(?im)^\s*"path"\s+"([A-Za-z]:[\\/][^"]+)"', config):
            path = Path(raw.replace("\\\\", "\\")) / "steamapps/common" / relative
            if ".." not in path.parts and path.is_file():
                return path
    except (ValueError, OSError):
        pass
    return initial


STATE = ROOT / "session.json"
STOP = ROOT / "retour-normal"
STEAM = steam_dir()
SETTINGS = STEAM / "config/steamvr.vrsettings"
ALYX_VIDEO = game_path(STEAM, "Half-Life Alyx/game/hlvr/cfg/video.txt")
COMPOSITOR_LOG = STEAM / "logs/vrcompositor.txt"
OPENVR = game_path(STEAM, "SteamVR/bin/win64/openvr_api.dll")
LINK = Path(os.environ["ProgramFiles"]) / "Oculus/Support/oculus-client/OculusClient.exe"
APP = "steam.app.546560"
RESOLUTION = "resolutionScale"
HOME_APP = "enableHomeApp"
ALYX_SCALE = 75
REMOTE = r"Software\Oculus\RemoteHeadset"
ENCODE_WIDTH = 3456
LINK_TIMEOUT = 600
RESTART_GRACE = 90
VR_PROCESSES = ("vrserver.exe", "vrcompositor.exe", "hlvr.exe")
CPU_MHZ = 3600
# Effets de rendu du préréglage PC bas livré avec Alyx. Les textures
# sont plafonnées séparément pour conserver de la mémoire vidéo pour Link.
ALYX_CAPS = {
    "r_texture_stream_max_resolution": "2048",
    "gpu_mem_level": "1",
    "r_high_quality_shadows": "1",
    "vr_single_light_fast_path_sun_cascade_0_texels_per_world": "3.000000",
    "vr_single_light_fast_path_sun_cascade_1_texels_per_world": "0.000000",
    "vr_shadow_level_placeholder": "0",
    "vr_enable_cached_lights": "0",
    "vr_aoproxy_enable": "0",
    "r_particle_max_detail_level": "0",
    "r_particle_max_draw_distance": "5000",
    "volume_fog_width": "96",
    "volume_fog_height": "96",
    "volume_fog_depth": "64",
}
ALYX_FLOORS = {"cl_particle_fallback_base": "4", "cl_particle_fallback_multiplier": "2.000000"}
VIDEO_ENTRY = re.compile(rb'(?m)^([ \t]*"setting\.([a-z0-9_]+)"[ \t]+")(-?\d+(?:\.\d+)?)(")')
POWERCFG = str(Path(os.environ["SystemRoot"]) / "System32/powercfg.exe")
HIGH_POWER = "8c5e7fda-e8bf-4a96-9a85-a6e23a8c635c"
QUIET = "Microsoft.QuietHoursProfile.AlarmsOnly"
PUSH = r"Software\Microsoft\Windows\CurrentVersion\PushNotifications"
RUN_ONCE = r"Software\Microsoft\Windows\CurrentVersion\RunOnce"
REGISTRY = {
    "capture": (r"Software\Microsoft\Windows\CurrentVersion\GameDVR", "AppCaptureEnabled", 0),
    "replay": (r"Software\Microsoft\Windows\CurrentVersion\GameDVR", "HistoricalCaptureEnabled", 0),
    "dvr": (r"System\GameConfigStore", "GameDVR_Enabled", 0),
    "game": (r"Software\Microsoft\GameBar", "AutoGameModeEnabled", 1),
}
HIDDEN = subprocess.CREATE_NO_WINDOW
KERNEL = ct.WinDLL("kernel32", use_last_error=True)
PTR = ct.c_void_p
def start_logging():
    ROOT.mkdir(exist_ok=True)
    logging.basicConfig(filename=ROOT / "mode-vr.log", encoding="utf-8",
                        format="%(asctime)s %(message)s", level=logging.INFO)


def atomic_write(path, data):
    temp = path.with_name(path.name + ".modevr.tmp")
    with temp.open("wb") as stream:
        stream.write(data)
        stream.flush()
        os.fsync(stream.fileno())
    temp.replace(path)


def save(state):
    atomic_write(STATE, json.dumps(state, indent=2).encode())


def run(args, timeout=12):
    result = subprocess.run(args, capture_output=True, timeout=timeout, creationflags=HIDDEN,
                            check=True, text=True, errors="replace")
    return result.stdout.strip()


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def msi_supported():
    # Match the source reviewed for this release and the same five MSI modules
    # checked by the helper. Do not request elevation on unsupported hardware.
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"HARDWARE\DESCRIPTION\System\BIOS") as key:
            if winreg.QueryValueEx(key, "SystemProductName")[0] != MODEL:
                return False
        if not COMPILER.is_file() or digest(SOURCE) != SOURCE_HASH:
            return False
        pins = re.findall(r'Module\(@?"([^"]+)", "([0-9A-F]{64})"\)', SOURCE.read_text(encoding="utf-8"))
        return len(pins) == 5 and all(digest(MSI_ROOT / f).upper() == h for f, h in pins)
    except (OSError, ValueError):
        return False


def build_cooler(directory):
    if not msi_supported():
        raise ValueError("MSI model or modules not supported")
    helper = Path(directory) / "ModeVR.CoolerBoost.exe"
    # Compile a verified copy in a fresh directory. No executable from the ZIP.
    source = Path(directory) / "CoolerBoost.cs"
    source.write_bytes(SOURCE.read_bytes())
    if digest(source) != SOURCE_HASH:
        raise ValueError("CoolerBoost.cs changed")
    subprocess.run([str(COMPILER), "/nologo", "/noconfig", "/target:winexe", "/platform:x86",
                    "/optimize+", "/codepage:65001", "/reference:System.dll",
                    "/reference:System.Core.dll", "/reference:System.Management.dll",
                    "/out:" + str(helper), str(source)], cwd=directory, check=True,
                   capture_output=True, timeout=30, creationflags=HIDDEN)
    return helper


COOLER_ALREADY_ON = "déjà actif, réglage conservé"
COOLER_CHECK = "retour à vérifier dans MSI Center"


def launch_cooler(token, directory):
    helper = build_cooler(directory)
    class ExecuteInfo(ct.Structure):
        _fields_ = [
            ("size", wt.DWORD), ("mask", wt.ULONG), ("window", wt.HWND),
            ("verb", wt.LPCWSTR), ("file", wt.LPCWSTR), ("params", wt.LPCWSTR),
            ("directory", wt.LPCWSTR), ("show", ct.c_int), ("instance", wt.HINSTANCE),
            ("idlist", PTR), ("classname", wt.LPCWSTR), ("key", wt.HKEY),
            ("hotkey", wt.DWORD), ("icon", wt.HANDLE), ("process", wt.HANDLE),
        ]

    info = ExecuteInfo(ct.sizeof(ExecuteInfo), 0x140, None, "runas", str(helper),
                       token, str(helper.parent), 0)  # NOCLOSEPROCESS | NOASYNC
    shell = ct.WinDLL("shell32", use_last_error=True)
    if not shell.ShellExecuteExW(ct.byref(info)) or not info.process:
        raise ct.WinError(ct.get_last_error())
    return info.process


class Cooling:
    """La fin du verrou rend la ventilation à MSI, même si Python disparaît."""
    def __init__(self):
        self.stack = ExitStack()
        self.process = self.lock = None
        self.status = "non demandé"
        self.before = self.during = None

    def handle(self, value):
        if not value:
            raise ct.WinError(ct.get_last_error())
        self.stack.callback(KERNEL.CloseHandle, PTR(value))
        return value

    def rpm(self, offset):
        return "%d / %d tr/min" % struct.unpack_from("<ii", self.speeds, offset)

    def start(self, test_only=False):
        if STOP.exists() or "hlvr.exe" in processes():
            return
        try:
            token = uuid.uuid4().hex
            name = "Local\\ModeVRCommunity.Cooler." + token
            KERNEL.CreateMutexW.restype = KERNEL.CreateEventW.restype = wt.HANDLE
            lock = self.handle(KERNEL.CreateMutexW(None, True, name))
            if ct.get_last_error() == 183:
                raise RuntimeError("Verrou déjà ouvert")
            self.lock = lock
            ready = self.handle(KERNEL.CreateEventW(None, True, False, name + ".ready"))
            self.speeds = self.stack.enter_context(mmap.mmap(-1, 24, tagname=name + ".rpm"))
            directory = self.stack.enter_context(tempfile.TemporaryDirectory(
                dir=ROOT, prefix="msi-", ignore_cleanup_errors=True))
            self.process = self.handle(launch_cooler(token, directory))
            handles = (wt.HANDLE * 2)(self.process, ready)
            outcome = KERNEL.WaitForMultipleObjects(2, handles, False, 18000)
            if outcome == 1 and not STOP.exists():
                self.status = "activation confirmée avant la partie"
                self.before, self.during = self.rpm(0), self.rpm(8)
                logging.info("Cooler Boost confirmé, avant %s, après %s", self.before, self.during)
                return
            self.status = "activation non confirmée"
        except Exception as exc:
            if getattr(exc, "winerror", None) == 1223:
                self.status = "autorisation refusée, réglage MSI conservé"
            else:
                self.status = "commande indisponible"
                logging.exception("Lancement de Cooler Boost")
        self.stop()
        if not STOP.exists() and self.status not in (COOLER_ALREADY_ON, COOLER_CHECK):
            if test_only:
                notice(f"Cooler Boost — {self.status}.\n"
                       "Le détail se trouve dans le journal ModeVR.", True)
            else:
                notice("Cooler Boost non confirmé. La VR continue.\n"
                       "Tu peux utiliser Fn + la touche ventilateur.", duration=4000)

    def stop(self):
        if self.lock is None and self.process is None:
            self.stack.close()
            return
        try:
            if self.lock and not KERNEL.ReleaseMutex(PTR(self.lock)):
                raise ct.WinError(ct.get_last_error())
            if self.process:
                handle = PTR(self.process)
                code = wt.DWORD()
                if (KERNEL.WaitForSingleObject(handle, 9500) != 0
                        or not KERNEL.GetExitCodeProcess(handle, ct.byref(code))):
                    raise RuntimeError("Réponse de la commande MSI indisponible")
                logging.info("Fin ventilation MSI, code %s, avant %s, boost %s, retour %s",
                             code.value, self.rpm(0), self.rpm(8), self.rpm(16))
                if code.value == 0:
                    self.status = "activation confirmée au départ, désactivation confirmée au retour"
                elif code.value == 10:
                    self.status = COOLER_ALREADY_ON
                elif code.value not in (11, 20, 30, 31, 32, 33, 34, 35, 36):
                    raise RuntimeError("Retour de la ventilation non confirmé")
        except Exception:
            logging.exception("Restauration Cooler Boost")
            self.status = COOLER_CHECK
            notice("Vérifie la ventilation dans MSI Center. Le retour après Cooler Boost "
                   "n’a pas pu être confirmé.", True)
        finally:
            self.stack.close()
            self.process = self.lock = None
            logging.info("Cooler Boost %s", self.status)


def test_cooling_only():
    """Essai volontaire hors VR, sans modifier la session, les applications ou le casque."""
    if STOP.exists() or STATE.exists() or set(processes()).intersection(VR_PROCESSES):
        notice("Quitte la VR et reviens au mode normal avant cet essai.", True)
        return
    cooling = Cooling()
    try:
        cooling.start(test_only=True)
    finally:
        cooling.stop()
    if cooling.status == COOLER_ALREADY_ON:
        notice("Cooler Boost était déjà actif. Aucun changement.", duration=5000)
    elif cooling.during and cooling.status != COOLER_CHECK:
        notice(f"Cooler Boost — {cooling.status}.\n\n"
               f"Avant l’essai   {cooling.before}\nPendant l’essai   {cooling.during}\n"
               "La vitesse peut redescendre progressivement.", duration=12000)


def reg_read(path, name):
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, path) as key:
            return winreg.QueryValueEx(key, name)[0]
    except FileNotFoundError:
        return None


def reg_write(path, name, value):
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, path) as key:
        if value is None:
            if reg_read(path, name) is not None:
                winreg.DeleteValue(key, name)
        else:
            kind = winreg.REG_SZ if isinstance(value, str) else winreg.REG_DWORD
            winreg.SetValueEx(key, name, 0, kind, value)
    if reg_read(path, name) != value:
        raise RuntimeError("Écriture non confirmée " + name)


def set_windows_toasts(enabled):
    """Modifier l'interrupteur Notifications de Windows via SystemSettings.DataModel."""
    runtime = ct.OleDLL("combase")
    runtime.RoInitialize(0)
    objects, strings = [], []

    def text_handle(text):
        handle = PTR()
        runtime.WindowsCreateString(text, len(text), ct.byref(handle))
        strings.append(handle)
        return handle

    def method(obj, slot, *args):
        table = ct.cast(obj, ct.POINTER(ct.POINTER(PTR))).contents
        return ct.WINFUNCTYPE(ct.HRESULT, PTR, *args)(table[slot])

    def obtain(function, *args):
        obj = PTR()
        function(*args, ct.byref(obj))
        if not obj:
            raise RuntimeError("Réglage Windows indisponible")
        objects.append(obj)
        return obj

    def interface(obj, iid):
        return obtain(method(obj, 0, PTR, PTR), obj, uuid.UUID(iid).bytes_le)

    try:
        instance = obtain(runtime.RoActivateInstance, text_handle("SystemSettings.DataModel.SettingsDatabase"))
        database = interface(instance, "d68a97b7-4f47-4cb6-9e1f-a01c1232f755")
        setting = obtain(method(database, 6, PTR, PTR), database,
                         text_handle("SystemSettings_Notifications_ShowAppNotifications"))
        field = text_handle("Value")
        factory = obtain(runtime.RoGetActivationFactory, text_handle("Windows.Foundation.PropertyValue"),
                         uuid.UUID("629bdbc8-d932-4ff4-96b9-8d96c5c1e858").bytes_le)
        boolean = obtain(method(factory, 17, ct.c_bool, PTR), factory, enabled)
        method(setting, 14, PTR, PTR)(setting, field, boolean)  # ISettingItem.SetValue
        for _ in range(20):
            time.sleep(0.1)
            if reg_read(PUSH, "ToastEnabled") == int(enabled):
                return
        raise RuntimeError("Interrupteur des notifications Windows non confirmé")
    finally:
        for obj in reversed(objects):
            table = ct.cast(obj, ct.POINTER(ct.POINTER(PTR))).contents
            ct.WINFUNCTYPE(ct.c_ulong, PTR)(table[2])(obj)
        for handle in strings:
            runtime.WindowsDeleteString(handle)
        ct.windll.combase.RoUninitialize()


def quiet_profile(value=None):
    # IQuietHoursSettings. Lire le profil choisi par l'utilisateur, pas la règle automatique.
    ole = ct.OleDLL("ole32")
    ole.CoInitialize(None)
    interface = PTR()
    clsid = uuid.UUID("f53321fa-34f8-4b7f-b9a3-361877cb94cf").bytes_le
    iid = uuid.UUID("6bff4732-81ec-4ffb-ae67-b6c1bc29631f").bytes_le
    try:
        ole.CoCreateInstance(clsid, None, 4, iid, ct.byref(interface))
        table = ct.cast(interface, ct.POINTER(ct.POINTER(PTR))).contents
        if value is not None:
            put = ct.WINFUNCTYPE(ct.HRESULT, PTR, ct.c_wchar_p)(table[4])
            put(interface, value)
        get = ct.WINFUNCTYPE(ct.HRESULT, PTR, ct.POINTER(PTR))(table[3])
        selected = PTR()
        get(interface, ct.byref(selected))
        try:
            return ct.wstring_at(selected) if selected else ""
        finally:
            ct.windll.ole32.CoTaskMemFree(selected)
    finally:
        if interface:
            ct.WINFUNCTYPE(ct.c_ulong, PTR)(table[2])(interface)
        ct.windll.ole32.CoUninitialize()


def power_plan():
    return re.search(r"[\da-fA-F-]{36}", run([POWERCFG, "/getactivescheme"]))[0].lower()


def configure_power(state):
    """Limiter la chaleur sur secteur, sans éditer les modes Windows existants."""
    plan = str(uuid.uuid4())
    remember(state, "vr_power", {"original": power_plan(), "temporary": plan})
    run([POWERCFG, "/duplicatescheme", HIGH_POWER, plan])
    run([POWERCFG, "/changename", plan, "Mode VR temporaire"])
    for key, value in (("PROCTHROTTLEMIN", 5), ("PROCTHROTTLEMIN1", 5),
                       ("PROCFREQMAX", CPU_MHZ), ("PROCFREQMAX1", CPU_MHZ)):
        run([POWERCFG, "/setacvalueindex", plan, "SUB_PROCESSOR", key, str(value)])
    run([POWERCFG, "/setactive", plan])
    if power_plan() != plan:
        raise RuntimeError("Profil d'alimentation VR non confirmé")
    logging.info("Profil VR temporaire sur secteur, CPU plafonné à %d MHz", CPU_MHZ)


def restore_power(saved):
    plan = str(uuid.UUID(saved["temporary"]))
    original = str(uuid.UUID(saved["original"]))
    if plan == original or plan == HIGH_POWER:
        raise ValueError("Identifiant de profil temporaire invalide")
    if power_plan() == plan:
        run([POWERCFG, "/setactive", original])
    if plan in run([POWERCFG, "/list"]).lower():
        run([POWERCFG, "/delete", plan])


def processes():
    class ProcessEntry(ct.Structure):
        _fields_ = [("size", wt.DWORD), ("usage", wt.DWORD), ("pid", wt.DWORD),
                    ("heap", ct.c_size_t), ("module", wt.DWORD), ("threads", wt.DWORD),
                    ("parent", wt.DWORD), ("priority", wt.LONG), ("flags", wt.DWORD),
                    ("name", wt.WCHAR * 260)]

    KERNEL.CreateToolhelp32Snapshot.restype = wt.HANDLE
    snapshot = KERNEL.CreateToolhelp32Snapshot(2, 0)
    if snapshot == PTR(-1).value:
        raise ct.WinError(ct.get_last_error())
    entry = ProcessEntry()
    entry.size = ct.sizeof(entry)
    names = {}
    try:
        more = KERNEL.Process32FirstW(PTR(snapshot), ct.byref(entry))
        if not more:
            raise ct.WinError(ct.get_last_error())
        while more:
            names.setdefault(entry.name.lower(), set()).add(entry.pid)
            more = KERNEL.Process32NextW(PTR(snapshot), ct.byref(entry))
    finally:
        KERNEL.CloseHandle(PTR(snapshot))
    return names


def steam_value(section, key):
    return json.loads(SETTINGS.read_bytes()).get(section, {}).get(key)


def write_steam(section_name, key, value):
    if "vrserver.exe" in processes():
        # OpenVR IVRSettings_003. Un client de fond ne remplace jamais le jeu.
        vr = ct.CDLL(str(OPENVR))
        error = ct.c_int()
        vr.VR_InitInternal(ct.byref(error), 3)
        if error.value:
            raise RuntimeError(f"OpenVR init {error.value}")
        try:
            vr.VR_GetGenericInterface.restype = ct.POINTER(PTR)
            api = vr.VR_GetGenericInterface(b"FnTable:IVRSettings_003", ct.byref(error))
            if not api or error.value:
                raise RuntimeError(f"OpenVR settings {error.value}")
            args = [ct.c_char_p, ct.c_char_p]
            params = [section_name.encode(), key.encode()]
            slot = 10  # RemoveKeyInSection
            if value is not None:
                slot = 1 if key == HOME_APP else 2  # SetBool / SetInt32
                args.append(ct.c_bool if key == HOME_APP else ct.c_int32)
                params.append(value)
            method = ct.WINFUNCTYPE(None, *args, ct.POINTER(ct.c_int))(api[slot])
            method(*params, ct.byref(error))
            if error.value:
                raise RuntimeError(f"OpenVR écriture {error.value}")
        finally:
            vr.VR_ShutdownInternal()
    else:
        raw = SETTINGS.read_bytes()
        data = json.loads(raw)
        section = data.setdefault(section_name, {})
        if value is None:
            section.pop(key, None)
        else:
            section[key] = value
        if "vrserver.exe" in processes() or raw != SETTINGS.read_bytes():
            raise RuntimeError("Configuration SteamVR en cours de modification")
        encoded = json.dumps(data, ensure_ascii=False, indent=3, separators=(",", " : ")) + "\n"
        atomic_write(SETTINGS, encoded.encode())
    for _ in range(25):
        time.sleep(0.2)
        if steam_value(section_name, key) == value:
            return
    raise RuntimeError(f"Réglage SteamVR non confirmé {key}")


class Nvidia:
    """Utilise les fonctions de capture exposées par NVIDIA App sur ce PC."""
    def __enter__(self):
        bridge = Path(os.environ["ProgramFiles"]) / "NVIDIA Corporation/NVIDIA App/McpServer/NvAppMcpServer.exe"
        self.client = subprocess.Popen([str(bridge)], creationflags=HIDDEN, stdin=subprocess.PIPE,
                                       stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        self.replies = queue.Queue()
        threading.Thread(target=self.read_replies, daemon=True).start()
        self.number = 0
        try:
            self.rpc("initialize", {"protocolVersion": "2025-03-26", "capabilities": {},
                                    "clientInfo": {"name": "ModeVR", "version": "1"}})
            self.rpc("notifications/initialized", {})
        except Exception:
            self.close()
            raise
        return self

    def read_replies(self):
        for line in self.client.stdout:
            self.replies.put(line)
        self.replies.put(None)

    def close(self):
        self.client.stdin.close()
        try:
            self.client.wait(timeout=2)
        except subprocess.TimeoutExpired:
            self.client.terminate()
            self.client.wait(timeout=2)

    def __exit__(self, *args):
        self.close()

    def rpc(self, method, params):
        message = {"jsonrpc": "2.0", "method": method, "params": params}
        if not method.startswith("notifications/"):
            self.number += 1
            message["id"] = self.number
        self.client.stdin.write((json.dumps(message) + "\n").encode())
        self.client.stdin.flush()
        if "id" not in message:
            return
        while line := self.replies.get(timeout=5):
            reply = json.loads(line)
            if reply.get("id") != self.number:
                continue
            result = reply.get("result", {})
            if not result or result.get("isError"):
                raise RuntimeError("Commande NVIDIA refusée")
            return result
        raise RuntimeError("Réponse NVIDIA absente")

    def status(self):
        return self.rpc("tools/call", {"name": "nvapp_overlay_get_status",
                                      "arguments": {}})["structuredContent"]

    def set_option(self, key, enable):
        tool = "nvapp_overlay_capture"
        options = {"enable": enable}
        if key == "statsOverlayEnabled":
            tool = "nvapp_overlay_configure_stats"
        else:
            options["action"] = {"highlightsEnabled": "toggle_highlights",
                                 "instantReplayEnabled": "toggle_instant_replay"}[key]
        self.rpc("tools/call", {"name": tool, "arguments": options})
        time.sleep(0.4)
        if self.status()[key] != enable:
            raise RuntimeError("NVIDIA n'a pas confirmé " + key)


ONEDRIVE = Path(os.environ["ProgramFiles"]) / "Microsoft OneDrive/OneDrive.exe"
OVERWOLF = Path(os.environ["ProgramFiles(x86)"]) / "Overwolf/OverwolfLauncher.exe"
RECOVER = subprocess.list2cmdline([str(Path(sys.executable).with_name("pythonw.exe")),
                                   "-I", str(Path(__file__).resolve()), "restore"])


def launch(args):
    subprocess.Popen(args, creationflags=HIDDEN, cwd=str(Path(args[0]).parent))


def paused_programs():
    if "studio" in OPTIONS:
        yield Path(os.environ["ProgramFiles"]) / "Android/Android Studio/bin/studio64.exe"


@contextmanager
def prevent_restarts():
    """Garder la main sur les ouvertures en lecture jusqu'à la sortie du mode VR.

    Les fichiers restent intacts. Les références sont aussi libérées par Windows
    si Python disparaît. Ni service, ni stratégie de sécurité, ni tâche planifiée.
    """
    KERNEL.CreateFileW.restype = wt.HANDLE
    with ExitStack() as stack:
        held = []
        for path in paused_programs():
            try:
                # Ne jamais suivre un raccourci vers un autre programme.
                if not path.is_file() or path.resolve(strict=True) != path or path.stat().st_nlink != 1:
                    continue
                # GENERIC_READ, FILE_SHARE_WRITE | FILE_SHARE_DELETE, OPEN_EXISTING.
                # Aucun droit d'écriture. La mise à jour par remplacement reste possible.
                handle = KERNEL.CreateFileW(str(path), 0x80000000, 0x06, None, 3, 0, None)
                if handle == PTR(-1).value:
                    raise ct.WinError(ct.get_last_error())
                probe = KERNEL.CreateFileW(str(path), 0x80000000, 7, None, 3, 0, None)
                if probe == PTR(-1).value and ct.get_last_error() == 32:
                    stack.callback(KERNEL.CloseHandle, PTR(handle))
                    held.append(path.name)
                else:
                    if probe != PTR(-1).value:
                        KERNEL.CloseHandle(PTR(probe))
                    KERNEL.CloseHandle(PTR(handle))
                    logging.warning("Relance non bloquée pour %s", path.name)
            except OSError as exc:
                logging.warning("Relance possible de %s, code %s", path.name, exc.winerror)
        logging.info("Relances temporairement bloquées %s", sorted(held))
        yield


def background_target(path):
    if path == ONEDRIVE:
        return "onedrive.exe"
    if path.is_relative_to(OVERWOLF.parent) and path.name.lower() == "overwolf.exe":
        return "overwolf.exe"
    return None


def close_background(pid, name):
    # Le client de la zone de notification ignore WM_CLOSE. Le gestionnaire Windows
    # demande une sortie normale à ce processus précis, sans forcer sa terminaison.
    class UniqueProcess(ct.Structure):
        _fields_ = [("pid", wt.DWORD), ("created", wt.FILETIME)]

    KERNEL.OpenProcess.restype = wt.HANDLE
    handle = KERNEL.OpenProcess(0x1000, False, pid)
    if not handle:
        return
    target = UniqueProcess(pid)
    try:
        path = ct.create_unicode_buffer(1024)
        length = wt.DWORD(len(path))
        if not KERNEL.QueryFullProcessImageNameW(PTR(handle), 0, path, ct.byref(length)):
            return
        if not name or background_target(Path(path.value)) != name:
            return
        times = [ct.byref(wt.FILETIME()) for _ in range(3)]
        if not KERNEL.GetProcessTimes(PTR(handle), ct.byref(target.created), *times):
            return
    finally:
        KERNEL.CloseHandle(PTR(handle))
    manager = ct.WinDLL("rstrtmgr")
    session = wt.DWORD()
    if manager.RmStartSession(ct.byref(session), 0, ct.create_unicode_buffer(33)):
        return
    try:
        result = manager.RmRegisterResources(session, 0, None, 1, ct.byref(target), 0, None)
        if not result:
            result = manager.RmShutdown(session, 0, None)
        logging.info("Arrêt %s, code Windows %d", name, result)
    finally:
        manager.RmEndSession(session)


def window_program(hwnd):
    """Identifier uniquement le propriétaire de la fenêtre signalée par Windows."""
    pid = wt.DWORD()
    ct.windll.user32.GetWindowThreadProcessId(wt.HWND(hwnd), ct.byref(pid))
    KERNEL.OpenProcess.restype = wt.HANDLE
    process = KERNEL.OpenProcess(0x1000, False, pid.value)
    if process:
        try:
            path = ct.create_unicode_buffer(1024)
            length = wt.DWORD(len(path))
            if KERNEL.QueryFullProcessImageNameW(PTR(process), 0, path, ct.byref(length)):
                return pid.value, Path(path.value)
        finally:
            KERNEL.CloseHandle(PTR(process))
    return None, None


def guard_windows(ready, stopping):
    """Réagir aux créations de fenêtres, sans minuterie de surveillance périodique."""
    user = ct.WinDLL("user32", use_last_error=True)
    user.SetWinEventHook.restype = wt.HANDLE
    user.SetTimer.restype = ct.c_size_t
    user.GetAncestor.restype = wt.HWND
    pending = {}
    handled = set()
    @ct.WINFUNCTYPE(None, wt.HANDLE, wt.DWORD, wt.HWND, wt.LONG, wt.LONG, wt.DWORD, wt.DWORD)
    def appeared(hook, event, hwnd, obj, child, thread, tick):
        if not hwnd or obj or child or stopping.is_set():
            return
        if user.GetAncestor(wt.HWND(hwnd), 2) != hwnd:
            return
        pid, path = window_program(hwnd)
        if not path or pid in handled or (pid, path) in pending.values():
            return
        if background_target(path) in OPTIONS:
            timer = user.SetTimer(None, 0, 1300, None)
            if timer:
                pending[timer] = (pid, path)

    hooks = []
    try:
        msg = wt.MSG()
        user.PeekMessageW(ct.byref(msg), None, 0, 0, 0)  # créer la file du thread
        for event in (0x8000, 0x8002):  # EVENT_OBJECT_CREATE, EVENT_OBJECT_SHOW
            hook = user.SetWinEventHook(event, event, None, appeared, 0, 0, 2)
            if not hook:
                raise ct.WinError(ct.get_last_error())
            hooks.append(hook)
        ready.set()
        while user.GetMessageW(ct.byref(msg), None, 0, 0) > 0 and not stopping.is_set():
            if msg.message == 0x0113 and msg.wParam in pending:  # WM_TIMER, un seul passage
                user.KillTimer(None, ct.c_size_t(msg.wParam))
                pid, path = pending.pop(msg.wParam)
                handled.add(pid)
                close_background(pid, background_target(path))
            else:
                user.TranslateMessage(ct.byref(msg))
                user.DispatchMessageW(ct.byref(msg))
    except Exception:
        logging.exception("Fermeture automatique des fenêtres indisponible")
    finally:
        ready.set()
        for hook in hooks:
            user.UnhookWinEvent(PTR(hook))
        for timer in pending:
            user.KillTimer(None, ct.c_size_t(timer))


@contextmanager
def window_guard():
    if not OPTIONS.intersection({"onedrive.exe", "overwolf.exe"}):
        yield
        return
    ready, stopping = threading.Event(), threading.Event()
    thread = threading.Thread(target=guard_windows, args=(ready, stopping), daemon=True)
    thread.start()
    ready.wait(3)
    try:
        yield
    finally:
        stopping.set()
        if thread.is_alive():
            ct.windll.user32.PostThreadMessageW(thread.native_id, 0x0012, 0, 0)  # WM_QUIT
            # Laisser finir une éventuelle fermeture par le gestionnaire Windows
            # avant de rouvrir les applications au retour sur le bureau.
            thread.join(15)


def remember(state, key, value):
    state[key] = value
    save(state)


def video_patch(data, undo=None):
    """Modifier les valeurs existantes sans réécrire les autres options du jeu."""
    changed = {}

    def update(match):
        key, current = match[2].decode(), match[3].decode()
        if undo is not None:
            if key not in undo or float(current) != float(undo[key][1]):
                return match[0]  # changement fait par le joueur entre-temps
            target = undo[key][0]
        elif key in ALYX_CAPS and float(current) > float(ALYX_CAPS[key]):
            target = ALYX_CAPS[key]
        elif key in ALYX_FLOORS and 0 <= float(current) < float(ALYX_FLOORS[key]):
            target = ALYX_FLOORS[key]
        else:
            return match[0]
        if key in changed:
            raise ValueError("Clé vidéo dupliquée " + key)
        changed[key] = [current, target]
        return match[1] + target.encode("ascii") + match[4]

    return VIDEO_ENTRY.sub(update, data), changed


def set_alyx_video(state=None, undo=None):
    if "hlvr.exe" in processes():
        if undo is not None:
            raise RuntimeError("Réglages vidéo à restaurer après la fermeture d’Alyx")
        logging.info("Alyx déjà ouvert, fichier vidéo préservé")
        return
    if not ALYX_VIDEO.is_file() and undo is None:
        return
    original = ALYX_VIDEO.read_bytes()
    patched, changed = video_patch(original, undo)
    if not changed:
        return
    if undo is None:
        atomic_write(ROOT / "alyx-video-avant.txt", original)
        remember(state, "alyx_video", changed)
    if "hlvr.exe" in processes() or original != ALYX_VIDEO.read_bytes():
        raise RuntimeError("Alyx ou sa configuration a changé")
    atomic_write(ALYX_VIDEO, patched)
    if ALYX_VIDEO.read_bytes() != patched:
        raise RuntimeError("Réglages vidéo d’Alyx non confirmés")
    logging.info("Alyx, %d options vidéo %s", len(changed),
                 "restaurées" if undo is not None else "allégées")


def meta_time(stamp, now):
    recorded = datetime.strptime(f"{now.year} {stamp.decode()}", "%Y %d/%m %H:%M:%S.%f")
    if recorded > now + timedelta(days=1):
        recorded = recorded.replace(year=now.year - 1)
    return recorded


def video_progress(lines, now):
    # Meta publie un compteur toutes les cinq secondes. Un casque détecté
    # peut rester bloqué sur la première image même si le son fonctionne.
    frames = []
    for line in lines:
        if any(event in line for event in (b"Hang detected on Main Thread",
                                          b"Destructing ImageStreamProducerChannel",
                                          b"disconnect_reason: device error",
                                          b"WinUsb_Initialize(")):
            frames.clear()
            continue
        if b"Total frames submitted to ULL:" not in line:
            continue
        match = re.match(rb"(\d\d/\d\d \d\d:\d\d:\d\d\.\d+).*?Total frames submitted to ULL: (\d+)", line)
        if not match:
            continue
        recorded = meta_time(match[1], now)
        if 0 <= (now - recorded).total_seconds() <= 14:
            frames.append((recorded, int(match[2])))
    if len(frames) < 2:
        return False
    (before, first), (after, last) = frames[-2:]
    elapsed = (after - before).total_seconds()
    return 3 <= elapsed <= 8 and last - first >= 30 * elapsed and (now - after).total_seconds() < 8


def link_log():
    # Les métadonnées des fichiers encore ouverts par OVRServer peuvent dater
    # du lancement du service. Le nom contient la date de démarrage complète.
    return max((ROOT.parent / "Oculus").glob("Service_*.txt"), key=lambda p: p.name, default=None)


class LinkStats:
    """Ne lire que les nouvelles lignes de Meta, sans recopier de données personnelles."""
    def __init__(self):
        self.path = self.frame = None
        self.pos = 0
        self.width = ""
        self.partial = b""
        self.last_video = None

    def sample(self):
        try:
            path = link_log()
            if not path:
                return ["", "", ""]
            with path.open("rb") as stream:
                end = stream.seek(0, os.SEEK_END)
                reset = path != self.path or end < self.pos or end - self.pos > 2**20
                if reset:
                    self.__init__()
                    self.path = path
                    self.pos = max(0, end - 2**20)
                stream.seek(self.pos)
                *lines, self.partial = (self.partial + stream.read(end - self.pos)).split(b"\n")
                self.pos = stream.tell()
            now = datetime.now()
            if reset:
                # Ignorer la largeur et les compteurs d'une ancienne connexion.
                lines = [line for line in lines if re.match(rb"\d\d/\d\d \d\d:\d\d:\d\d\.\d{3}", line)
                         and (b"Total frames submitted to ULL:" in line or b"setGpuStreamChannelParms(width=" in line
                              or b"event=oculus_pc_xrs_stats_event" in line)
                         and 0 <= (now - meta_time(line[:18], now)).total_seconds() <= 90]
            result = self.metrics(lines, reset)
            if not self.last_video or (now - self.last_video).total_seconds() > 15:
                return ["", "", result[2] or ""]
            return result
        except (OSError, ValueError, IndexError):
            return ["", "", ""]

    def metrics(self, lines, reset=False):
        dropped = 0
        rate = ""
        for line in lines:
            if b"due to encoder backup" in line and b"Dropping frame " in line:
                dropped += 1
            elif b"Total frames submitted to ULL: " in line:
                count = int(line.split(b"ULL: ", 1)[1].split(b",", 1)[0])
                stamp = meta_time(line[:18], datetime.now())
                self.last_video = stamp
                if self.frame:
                    last, previous = self.frame
                    elapsed = (stamp - last).total_seconds()
                    if 3 <= elapsed <= 8 and count >= previous:
                        rate = round((count - previous) / elapsed, 1)
                self.frame = stamp, count
            elif b"setGpuStreamChannelParms(width=" in line or b"event=oculus_pc_xrs_stats_event" in line:
                found = re.search(rb"(?:Parms\(width|encode_width)=(\d+)", line)
                if found:
                    self.width = int(found[1])
        # La première lecture inclut la fin éventuelle d'une autre partie.
        return [self.width, "" if reset else rate, "" if reset else dropped]


def link_ready(names):
    if "oculusdash.exe" not in names:
        return False
    try:
        latest = link_log()
        if latest is None:
            return False
        with latest.open("rb") as stream:
            stream.seek(max(0, stream.seek(0, os.SEEK_END) - 512 * 1024))
            return video_progress(stream.read().splitlines(), datetime.now())
    except (OSError, ValueError):
        return False


def wait_for_link(steam_link=False, summary=""):
    if steam_link:
        logging.info("En attente de SteamVR via Steam Link, sans démarrer le client Meta")
        notice(summary + tr("Ouvre Steam Link dans le Quest et connecte-toi au PC.\n"
                            "Laisse Quest Link déconnecté pendant cet essai.",
                            "Open Steam Link in your Quest and connect to this PC.\n"
                            "Keep Quest Link disconnected during this test."), duration=6500)
        deadline = time.monotonic() + LINK_TIMEOUT
        while not STOP.exists() and time.monotonic() < deadline:
            if "vrserver.exe" in processes():
                return True
            time.sleep(1)
        return False
    names = processes()
    if "vrserver.exe" in names or link_ready(names):
        return True
    if "oculusdash.exe" not in names and "client.exe" not in names and "oculusclient.exe" not in names:
        launch([str(LINK)])
    logging.info("En attente du flux vidéo Link")
    notice(summary + tr("Active Quest Link dans le casque et garde-le sur la tête.\n"
                        "SteamVR démarrera quand les images défileront.\n"
                        "Attente maximale de 10 min. « Restaurer » pour annuler.",
                        "Enable Quest Link and keep the headset on.\n"
                        "SteamVR will start when the video is moving.\n"
                        "Timeout 10 min. Choose Restore to cancel."), duration=6500)
    deadline = time.monotonic() + LINK_TIMEOUT
    while not STOP.exists() and time.monotonic() < deadline:
        names = processes()
        if "vrserver.exe" in names or link_ready(names):
            return True
        time.sleep(1)
    logging.info("Attente Link annulée ou expirée")
    return False


def select_quiet_profile(target):
    # La première lecture après l'écriture peut encore indiquer l'ancien profil.
    # Ne pas réécrire en boucle si Windows applique une règle automatique.
    if quiet_profile(target) == target:
        return True
    for delay in (0.1, 0.2, 0.4, 0.6):
        time.sleep(delay)
        if quiet_profile() == target:
            return True
    return False


def silence_notifications(state):
    reg_write(RUN_ONCE, "ModeVRCommunity_Retour", RECOVER)
    # Ces deux réglages sont indépendants. Leur indisponibilité ne doit jamais
    # interrompre la ventilation, la préparation de Link ou le lancement du jeu.
    quiet = muted = False
    try:
        profile = quiet_profile()
        if profile == QUIET:
            quiet = True
        elif profile:
            remember(state, "quiet", profile)
            quiet = select_quiet_profile(QUIET)
    except Exception:
        logging.exception("Profil Ne pas déranger indisponible, poursuite de la préparation VR")
    try:
        previous = reg_read(PUSH, "ToastEnabled")
        if previous != 0:
            remember(state, "toasts", previous)
            set_windows_toasts(False)
        muted = reg_read(PUSH, "ToastEnabled") == 0
    except Exception:
        logging.exception("Interrupteur des notifications indisponible, poursuite de la préparation VR")
    logging.info("Notifications Windows, Ne pas déranger confirmé=%s, fenêtres coupées=%s", quiet, muted)
    return muted


def prepare_stream(state, steam_link=False):
    try:
        set_alyx_video(state)
    except (OSError, RuntimeError, ValueError):
        logging.exception("Options vidéo internes à Alyx indisponibles")
    if steam_link:
        if "vrserver.exe" not in processes():
            try_configure_steam(state)
        return
    # Link choisit la taille de l'encodeur à la connexion, avant SteamVR.
    try:
        width = reg_read(REMOTE, "EncodeWidth")
        if width in (None, 0) or width > ENCODE_WIDTH:
            remember(state, "link_width", width)
            reg_write(REMOTE, "EncodeWidth", ENCODE_WIDTH)
        logging.info("Largeur Link demandée %s px, effective à la prochaine connexion",
                     reg_read(REMOTE, "EncodeWidth"))
    except (OSError, RuntimeError, TypeError):
        logging.exception("Réglage de l'encodeur Link indisponible")
    if "vrserver.exe" not in processes():
        try_configure_steam(state)


def configure_steam(state):
    scale = steam_value(APP, RESOLUTION)
    home = steam_value("steamvr", HOME_APP)
    cold = "vrserver.exe" not in processes()
    if (cold or scale is None or scale > ALYX_SCALE) and "home" not in state and "alyx_scale" not in state:
        atomic_write(ROOT / "steamvr-avant.vrsettings", SETTINGS.read_bytes())
    if cold and home is not False:
        if "home" not in state:
            remember(state, "home", home)
        write_steam("steamvr", HOME_APP, False)
    if scale is None or scale > ALYX_SCALE:
        if "alyx_scale" not in state:
            remember(state, "alyx_scale", scale)
        write_steam(APP, RESOLUTION, ALYX_SCALE)
    logging.info("Alyx %s %%", steam_value(APP, RESOLUTION))


def try_configure_steam(state):
    try:
        configure_steam(state)
        return True
    except (OSError, RuntimeError, ValueError, TypeError):
        logging.exception("Réglages SteamVR indisponibles, maintien du mode silencieux")
        return False


def configure(state, steam_link=False):
    for key, (path, name, target) in (REGISTRY.items() if "capture" in OPTIONS else ()):
        previous = reg_read(path, name)
        if previous != target:
            remember(state, key, previous)
            reg_write(path, name, target)
    steam_ready = try_configure_steam(state)
    if STOP.exists():
        return False
    if "hlvr.exe" in processes():
        logging.info("Alyx déjà ouvert, préparation des applications ignorée")
        return True
    if "capture" in OPTIONS:
        try:
            with Nvidia() as nv:
                options = nv.status()
                for option in ("highlightsEnabled", "instantReplayEnabled", "statsOverlayEnabled"):
                    if options.get(option) and not options.get("recordingActive"):
                        remember(state, option, True)
                        nv.set_option(option, False)
                        logging.info("NVIDIA désactivé %s", option)
        except Exception:
            logging.exception("Options NVIDIA indisponibles")
    names = processes()
    if "hlvr.exe" not in names and not STOP.exists():
        if "overwolf.exe" in OPTIONS and "overwolf.exe" in names and OVERWOLF.is_file():
            remember(state, "overwolf", True)
            for pid in names["overwolf.exe"]:
                close_background(pid, "overwolf.exe")
        if STOP.exists() or "hlvr.exe" in processes():
            return not STOP.exists()
        if "onedrive.exe" in OPTIONS and "onedrive.exe" in names and ONEDRIVE.is_file():
            remember(state, "onedrive", True)
            try:
                run([ONEDRIVE, "/shutdown"])
            except Exception:
                logging.exception("Arrêt OneDrive")
    if not steam_ready and not STOP.exists():
        try_configure_steam(state)
    names = processes()
    if "vrserver.exe" not in names and not STOP.exists():
        if steam_link:
            return True  # silent_session attend la reconnexion de SteamVR sans lancer Meta
        if not link_ready(names) and not wait_for_link():
            logging.warning("Flux Link perdu avant le lancement")
            return False
        if "vrserver.exe" not in processes() and not STOP.exists():
            os.startfile("steam://run/250820")
    return True


def restore_item(key, previous):
    if key == "toasts":
        if reg_read(PUSH, "ToastEnabled") == 0:
            set_windows_toasts(True)
            if previous is None:
                reg_write(PUSH, "ToastEnabled", None)
    elif key in REGISTRY:
        path, name, target = REGISTRY[key]
        if reg_read(path, name) == target:
            reg_write(path, name, previous)
    elif key == "quiet" and quiet_profile() == QUIET:
        if not select_quiet_profile(previous):
            raise RuntimeError("Échec du retour au profil initial")
    elif key == "alyx_video":
        set_alyx_video(undo=previous)
    elif key == "link_width" and reg_read(REMOTE, "EncodeWidth") == ENCODE_WIDTH:
        reg_write(REMOTE, "EncodeWidth", previous)
    elif key == "alyx_scale" and steam_value(APP, RESOLUTION) == ALYX_SCALE:
        write_steam(APP, RESOLUTION, previous)
    elif key == "scale" and steam_value(APP, RESOLUTION) == 80:
        write_steam(APP, RESOLUTION, previous)
    elif key == "home" and steam_value("steamvr", HOME_APP) is False:
        write_steam("steamvr", HOME_APP, previous)
    elif key == "vr_power":
        restore_power(previous)
    elif key == "power" and power_plan() == HIGH_POWER:
        run([POWERCFG, "/setactive", previous])
    elif key == "onedrive" and "onedrive.exe" not in processes():
        launch([str(ONEDRIVE), "/background"])
    elif key == "overwolf" and "overwolf.exe" not in processes():
        launch([str(OVERWOLF), "-overwolfsilent"])
    elif key in ("highlightsEnabled", "instantReplayEnabled", "statsOverlayEnabled"):
        with Nvidia() as nv:
            if nv.status()[key] is False:
                nv.set_option(key, True)


def wait_for_alyx_shutdown():
    KERNEL.OpenProcess.restype = wt.HANDLE
    for pid in processes().get("hlvr.exe", ()):
        handle = KERNEL.OpenProcess(0x00100000, False, pid)
        if handle:
            try:
                logging.info("Windows restauré, attente de la sortie d’Alyx pour le réglage vidéo")
                KERNEL.WaitForSingleObject(PTR(handle), 0xFFFFFFFF)
            finally:
                KERNEL.CloseHandle(PTR(handle))


def restore(wait_video=False):
    if not STATE.exists():
        return True
    state = json.loads(STATE.read_bytes())
    order = {"quiet": 1, "toasts": 1, "alyx_video": 2}
    for key, previous in sorted(state.items(), key=lambda item: order.get(item[0], 0)):
        try:
            if key == "alyx_video" and wait_video:
                wait_for_alyx_shutdown()
            restore_item(key, previous)
            del state[key]
            save(state)
        except Exception:
            logging.exception("À restaurer %s", key)
    if state:
        logging.warning("Restauration incomplète %s", list(state))
        return False
    if reg_read(RUN_ONCE, "ModeVRCommunity_Retour") == RECOVER:
        reg_write(RUN_ONCE, "ModeVRCommunity_Retour", None)
    STATE.unlink()
    logging.info("Mode normal restauré")
    return True


def thermal_counters():
    """Deux lectures hors jeu, jamais de sondage de la carte pendant la partie."""
    fields = ("sw_thermal_slowdown", "hw_thermal_slowdown", "sw_power_cap")
    query = ",".join("clocks_event_reasons_counters." + key for key in fields)
    try:
        tool = Path(os.environ["SystemRoot"]) / "System32/nvidia-smi.exe"
        result = run([str(tool), "-i", "0", "--query-gpu=" + query,
                      "--format=csv,noheader,nounits"], timeout=4)
        values = tuple(int(value.strip()) for value in result.split(","))
        if len(values) == 3:
            return values
    except (OSError, ValueError, subprocess.SubprocessError):
        logging.warning("Compteurs NVIDIA indisponibles")
    return None


def compositor_events(started):
    stalls = watchdogs = disjoint = 0
    first = None
    with COMPOSITOR_LOG.open("rb") as stream:
        stream.seek(max(0, stream.seek(0, os.SEEK_END) - 4 * 1024 * 1024))
        for line in stream:
            frozen = b"WaitForAcquire timed out" in line
            watchdog = b"Watchdog timeout" in line
            invalid = b"Aborting GetDeltas" in line
            if not (frozen or watchdog or invalid):
                continue
            try:
                stamp = datetime.strptime(line[:28].decode("ascii"), "%a %b %d %Y %H:%M:%S.%f")
            except ValueError:
                continue
            if stamp >= started:
                stalls += int(frozen)
                watchdogs += int(watchdog)
                disjoint += int(invalid)
                first = first or stamp
    return stalls, watchdogs, disjoint, first


def link_session_summary(started, ended):
    """Relire les statistiques déjà produites par Meta, uniquement après la VR."""
    path = link_log()
    if not path:
        return []
    widths = set()
    busiest = None
    with path.open("rb") as stream:
        stream.seek(max(0, stream.seek(0, os.SEEK_END) - 16 * 1024 * 1024))
        for line in stream:
            if (b"event=oculus_pc_xrs_stats_event" not in line
                    and b"setGpuStreamChannelParms(width=" not in line):
                continue
            try:
                stamp = meta_time(line[:18], ended)
            except ValueError:
                continue
            if not started <= stamp <= ended:
                continue
            width = re.search(rb"(?:Parms\(width|encode_width)=(\d{1,5})\b", line)
            if width and int(width[1]):
                widths.add(int(width[1]))
            count = re.search(rb"\bencoder_backups=(\d{1,10})\b", line)
            if count and (busiest is None or int(count[1]) > busiest[0]):
                busiest = int(count[1]), stamp
    result = []
    if widths:
        result.append("Largeur d’encodage rapportée par Meta en pixels   "
                      + ", ".join(str(w) for w in sorted(widths)))
        if max(widths) > ENCODE_WIDTH:
            result.append(f"Largeur supérieure à {ENCODE_WIDTH} px. Déconnecter Quest Link avant "
                          "de lancer le mode VR puis reconnecter le casque à l’invite.")
    if busiest:
        result.append(f"Retards de l’encodeur Meta, maximum sur un intervalle   "
                      f"{busiest[0]} (relevé de {busiest[1]:%H:%M:%S})")
    return result


def after_session(started, baseline, cooling_status=None, steam_link=False):
    if any(n in VR_PROCESSES for n in processes()):
        return
    ended = datetime.now()
    elapsed = (ended - started).total_seconds()
    if elapsed < 30:
        return
    end = thermal_counters()
    report = [f"Session VR du {started:%d/%m/%Y} de {started:%H:%M:%S} à {ended:%H:%M:%S}",
              "Lecture avant connexion et après la sortie. Durées incluant la préparation et le retour au bureau.",
              ""]
    if cooling_status:
        report.append("Cooler Boost MSI — " + cooling_status + ".")
    if baseline is not None and end is not None:
        for label, old, new in zip(("Limitation thermique logicielle", "Limitation thermique matérielle",
                                    "Limitation de puissance"), baseline, end):
            seconds = (new - old) / 1e6
            if 0 <= seconds <= elapsed + 5:
                report.append(f"{label} du GPU pendant {seconds:.1f} s")
            else:
                report.append(f"{label} du GPU indéterminée (compteur réinitialisé)")
    else:
        report.append("Compteurs NVIDIA indisponibles.")
    report.append("")
    try:
        stalls, stops, errors, first = compositor_events(started)
        report.extend([f"Délais de synchronisation SteamVR dépassés   {stalls}",
                       f"Arrêts du moteur de rendu par le mécanisme de surveillance   {stops}",
                       f"Erreurs de chronométrage graphique   {errors}"])
        if first:
            report.append(f"Premier signal de cette série à {first:%H:%M:%S}.")
    except OSError:
        report.append("Journal de rendu SteamVR indisponible.")
    if not steam_link:
        try:
            summary = link_session_summary(started, ended)
            report.extend(summary or ["Aucune statistique récente de Quest Link dans le dernier journal."])
        except OSError:
            report.append("Journal de Quest Link indisponible.")
    report.extend(["", "Ces durées cumulées ne donnent pas la température au moment d’un éventuel gel."])
    atomic_write(ROOT / "Derniere-session-VR.txt", ("\n".join(report) + "\n").encode("utf-8-sig"))


def wait_for_vr_exit(ids):
    """Dormir jusqu'à l'arrêt d'un processus VR ou au signal « Mode normal »."""
    KERNEL.FindFirstChangeNotificationW.restype = wt.HANDLE
    KERNEL.OpenProcess.restype = wt.HANDLE
    with ExitStack() as stack:
        # Le raccourci de retour crée le fichier STOP dans ROOT, même entre deux démarrages.
        stop = KERNEL.FindFirstChangeNotificationW(str(ROOT), False, 1)  # FILE_NOTIFY_CHANGE_FILE_NAME
        if stop == PTR(-1).value:
            time.sleep(2)
            return
        stack.callback(KERNEL.FindCloseChangeNotification, PTR(stop))
        handles = [stop]
        for pid in ids:
            handle = KERNEL.OpenProcess(0x00100000, False, pid)  # SYNCHRONIZE
            if handle:
                stack.callback(KERNEL.CloseHandle, PTR(handle))
                handles.append(handle)
        if STOP.exists():
            return
        if len(handles) == 1 or len(handles) > 64:
            time.sleep(2)
            return
        array = (wt.HANDLE * len(handles))(*handles)
        result = KERNEL.WaitForMultipleObjects(len(handles), array, False, 0xFFFFFFFF)
        if result == -1:
            time.sleep(2)


def silent_session():
    # Aucun relevé matériel, ouverture de journal Meta ou lancement d'outil en jeu.
    deadline = time.monotonic() + 120
    seen = False
    while not STOP.exists():
        names = processes()
        ids = {pid for name in VR_PROCESSES for pid in names.get(name, ())}
        if ids:
            seen = True
            wait_for_vr_exit(ids)
            deadline = time.monotonic() + RESTART_GRACE
        elif time.monotonic() >= deadline:
            if not seen:
                raise RuntimeError("SteamVR ne démarre pas")
            return
        else:
            time.sleep(2)


def notice(message, error=False, duration=None):
    if "en" in OPTIONS:
        message = english_notice(message)
    if "hlvr.exe" not in processes():
        ct.windll.user32.MessageBoxTimeoutW(None, message, "ModeVR Community", 0x10 if error else 0x40,
                                           0, duration or (9000 if error else 2200))


def main(action):
    with (ROOT / "mode.lock").open("a+b") as lock:
        try:
            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError:
            if action == "restore":
                STOP.touch()
                for _ in range(80):
                    time.sleep(0.5)
                    try:
                        remaining = json.loads(STATE.read_bytes())
                    except FileNotFoundError:
                        return
                    if set(remaining) == {"alyx_video"} and "hlvr.exe" in processes():
                        return
                notice("Vérifie la restauration dans le journal ModeVR.", True)
            else:
                notice("Le profil VR est déjà en cours.")
            return
        if action == "testcooler":
            test_cooling_only()
            return
        STOP.unlink(missing_ok=True)
        if not restore(wait_video=action == "restore"):
            notice("Restauration partielle. Relance Mode normal après le démarrage des applications.", True)
            return
        if action == "restore":
            notice("Mode normal actif.")
            return
        logging.info("Préparation VR")
        started = datetime.now()
        baseline = None
        entered = False
        cooling = Cooling()
        try:
            if "cooler" in OPTIONS:
                cooling.start()
            if STOP.exists():
                return
            state = {}
            save(state)
            if "quiet" in OPTIONS:
                muted = silence_notifications(state)
            else:
                reg_write(RUN_ONCE, "ModeVRCommunity_Retour", RECOVER)
                muted = True
            if not set(processes()).intersection(VR_PROCESSES):
                baseline = thermal_counters()
            try:
                if "power" in OPTIONS:
                    configure_power(state)
            except (OSError, RuntimeError, subprocess.SubprocessError):
                logging.exception("Profil thermique indisponible, réglages VR conservés")
            if STOP.exists():
                return
            steam_link = action == "steamlink"
            prepare_stream(state, steam_link)
            summary = "Mode VR en préparation. Cooler Boost — " + cooling.status + ".\n"
            if not muted:
                summary += "La coupure des notifications n’a pas pu être confirmée.\n"
            if "en" in OPTIONS:
                status = english_status(cooling.status)
                summary = "Preparing ModeVR. Cooler Boost — " + status + ".\n"
                if not muted:
                    summary += "Could not confirm notification muting.\n"
            logging.info("Préparation avant connexion terminée. %s", summary.strip().replace("\n", " "))
            if not wait_for_link(steam_link, summary) or STOP.exists():
                if not STOP.exists():
                    notice("Connexion VR indisponible. Retour au mode normal.", True)
                return
            if not configure(state, steam_link):
                if not STOP.exists():
                    notice("Le flux Quest Link s'est arrêté. Retour au mode normal.", True)
                return
            if not STOP.exists():
                # Libérer les applications avant restore(), y compris en cas d'erreur.
                with prevent_restarts(), window_guard():
                    entered = True
                    logging.info("Mode VR actif sans mesures")
                    silent_session()
        except Exception:
            logging.exception("Session VR interrompue")
            notice("Mode VR interrompu. Les réglages vont être rétablis.\n"
                   "Relance « Mode VR - Activer » avant de jouer.", True)
        finally:
            manual = STOP.exists()
            cooling.stop()
            if not restore(wait_video=True):
                notice("Restauration partielle. Relance Mode normal.", True)
            elif manual:
                notice("Mode normal restauré.")
            STOP.unlink(missing_ok=True)
            if entered and not manual:
                try:
                    after_session(started, baseline, cooling.status, steam_link)
                except Exception:
                    logging.exception("Bilan après fermeture indisponible")



# Public launcher. Do not write to the registry, create logs or request UAC
# while checking prerequisites or drawing the menu.
FLAGS = {"cooler", "quiet", "power", "capture", "studio", "onedrive.exe", "overwolf.exe", "en"}
PYTHONW = Path(sys.executable).with_name("pythonw.exe")


def tr(fr, en):
    return en if "en" in OPTIONS else fr


def english_status(status):
    return {
        "non demandé": "not requested",
        "activation confirmée avant la partie": "enabled",
        "activation confirmée au départ, désactivation confirmée au retour": "enabled then switched off",
        COOLER_ALREADY_ON: "already enabled, kept on",
        "autorisation refusée, réglage MSI conservé": "permission declined, MSI setting unchanged",
        "activation non confirmée": "activation not confirmed",
        "commande indisponible": "unavailable",
        COOLER_CHECK: "check fan settings in MSI Center",
    }.get(status, "status unavailable")


def english_notice(message):
    translations = {
        "Cooler Boost non confirmé": "Fan boost not confirmed. VR will continue with the current settings.",
        "Vérifie la ventilation": "Check MSI Center. Fan restoration could not be confirmed.",
        "Quitte la VR": "Exit VR and restore the profile before trying the fan test.",
        "Cooler Boost était": "Cooler Boost is already on. No changes were made.",
        "Vérifie la restauration": "Check the restoration in the ModeVR-Community log.",
        "Le profil VR": "ModeVR is already running.",
        "Restauration partielle": "Some settings could not be restored. Exit VR and run Restore again.",
        "Mode normal actif": "Normal mode is active.",
        "Connexion VR": "VR connection unavailable. Restoring settings.",
        "Le flux Quest": "Quest Link stopped. Restoring settings.",
        "Mode VR interrompu": "VR setup stopped. Settings will be restored. Restart ModeVR before playing.",
        "Mode normal restauré": "Settings restored.",
    }
    if message.startswith("Cooler Boost — "):
        desc = message.splitlines()[0].split(" — ", 1)[1].rstrip(".")
        tail = message.partition("\n")[2]
        if "Avant l’essai" in tail:
            tail = tail.replace("Avant l’essai", "Before").replace("Pendant l’essai", "During")
            tail = tail.replace("tr/min", "RPM").replace(
                "La vitesse peut redescendre progressivement.", "Speeds may decrease gradually.")
        else:
            tail = "See the ModeVR-Community log."
        return "Cooler Boost — " + english_status(desc) + ".\n" + tail
    return next((v for k, v in translations.items() if message.startswith(k)), message)


def preflight(steam_link=False):
    issues = []
    if sys.getwindowsversion().build < 22000 or ct.sizeof(PTR) != 8 or sys.version_info < (3, 11):
        issues.append("Windows 11 x64 + Python 3.11+ x64")
    if ct.windll.shell32.IsUserAnAdmin():
        issues.append(tr("Utiliser une session sans élévation.", "Run without administrator elevation."))
    if not PYTHONW.is_file():
        issues.append("pythonw.exe")
    if len(RECOVER) >= 260:
        issues.append(tr("Extraire dans un chemin plus court.", "Extract to a shorter path."))
    if STATE.exists():
        issues.append(tr("Utiliser d’abord Restaurer.", "Choose Restore first."))
    if (ROOT.parent / "ModeVR/session.json").exists():
        issues.append(tr("Fermer l’autre profil VR.", "Close the other VR profile."))
    names = processes()
    if any(n in names for n in VR_PROCESSES):
        issues.append(tr("Quitter Alyx et SteamVR.", "Exit Alyx and SteamVR."))
    if link_ready(names):
        issues.append(tr("Déconnecter Quest Link.", "Disconnect Quest Link."))
    for path in [STEAM / "steam.exe", OPENVR, ALYX_VIDEO, SETTINGS] + ([] if steam_link else [LINK]):
        if not path.is_file():
            issues.append(str(path))
    if SETTINGS.is_file():
        try:
            values = json.loads(SETTINGS.read_bytes())
            if not isinstance(values, dict) or not all(
                    isinstance(values.get(section, {}), dict) for section in ("steamvr", APP)):
                raise ValueError()
            scale = values.get(APP, {}).get(RESOLUTION)
            if scale is not None and type(scale) is not int:
                raise ValueError()
        except (OSError, ValueError):
            issues.append(tr("Fichier SteamVR illisible ou inattendu.", "Unexpected SteamVR configuration."))
    if ALYX_VIDEO.is_file():
        try:
            raw = ALYX_VIDEO.read_bytes()
            if not VIDEO_ENTRY.search(raw):
                raise ValueError()
            video_patch(raw)
        except (ValueError, OSError):
            issues.append(tr("Format vidéo Alyx inconnu.", "Unknown Alyx video format."))
    return issues


def menu():
    import tkinter as tk
    from tkinter import messagebox
    if ct.windll.kernel32.GetUserDefaultUILanguage() & 1023 != 12:
        OPTIONS.add("en")
    ct.windll.user32.SetProcessDPIAware()
    root = tk.Tk()
    root.title("ModeVR  ·  PCVRStability")
    root.resizable(False, False)
    root.configure(bg="#101a2b")
    language = tk.StringVar(value="en" if "en" in OPTIONS else "fr")
    link = tk.StringVar(value="start")
    flags = {f: tk.BooleanVar(value=False) for f in FLAGS - {"en"}}
    msi = msi_supported()
    def launch_session(action):
        args = [str(PYTHONW), "-I", "-B", str(Path(__file__).resolve()), action]
        if language.get() == "en":
            args.append("en")
        if action in ("start", "steamlink"):
            args.extend(k for k, item in flags.items() if item.get())
            issues = preflight(action == "steamlink")
            if issues:
                messagebox.showwarning("ModeVR", "\n".join(issues), parent=root)
                return
        if action == "testcooler" or "cooler" in args:
            if not msi or not messagebox.askokcancel("MSI Cooler Boost",
                    tr("L’outil local non signé va demander l’autorisation Windows pour accélérer "
                       "les ventilateurs. Vérifie le code et garde les grilles dégagées.",
                       "The locally built, unsigned fan tool will ask for Windows approval. "
                       "Review the code and keep the air vents clear."), parent=root):
                return
        try:
            subprocess.Popen(args, cwd=str(Path(__file__).resolve().parent), creationflags=HIDDEN)
        except OSError as exc:
            messagebox.showerror("ModeVR", str(exc), parent=root)
            return
        root.destroy()

    def draw():
        for w in root.winfo_children():
            w.destroy()
        if language.get() == "en":
            OPTIONS.add("en")
        else:
            OPTIONS.discard("en")
        panel = tk.Frame(root, bg="#101a2b", padx=26, pady=18)
        panel.pack(fill="both")
        fg, bg, accent = "#ebf2ff", "#101a2b", "#6ce8cf"
        def line(txt, colour=fg, size=10, bold=False):
            label = tk.Label(panel, text=txt, bg=bg, fg=colour, justify="left",
                             font=("Segoe UI",size,"bold" if bold else "normal"))
            label.pack(anchor="w", pady=2)
        def button(parent, text, cmd, primary=False):
            return tk.Button(parent, text=text, command=cmd, relief="flat", borderwidth=0,
                             bg=accent if primary else "#223655", fg=bg if primary else fg,
                             font=("Segoe UI",10,"bold"), padx=12, pady=6, cursor="hand2")
        def switch():
            language.set("fr" if language.get()=="en" else "en")
            draw()
        head = tk.Frame(panel, bg=bg)
        head.pack(fill="x")
        tk.Label(head, text="ModeVR", bg=bg, fg=fg,
                 font=("Segoe UI",22,"bold")).pack(side="left")
        button(head,tr("English","Français"),switch).pack(side="right")
        line("HALF-LIFE  ALYX    /    QUEST  3    /    " + VERSION.upper(), accent, 9, True)
        line(tr("Plafonds temporaires de 75 % pour Alyx et de 3 456 px pour Quest Link.",
                "Temporary caps of 75% for Alyx and 3,456 px for Quest Link."))
        line(tr("Effets allégés et accueil SteamVR suspendu. Ferme la VR avant le départ.",
                "Lower effects and SteamVR Home off. Close VR before starting."),"#b9c9dc")
        rail = tk.Frame(panel,bg=bg)
        rail.pack(fill="x",pady=8)
        style = dict(bg=bg, fg=fg, selectcolor="#293e5e", activebackground=bg,
                     activeforeground=accent, font=("Segoe UI",10), disabledforeground="#8495aa")
        for value,text in (("start","Quest Link · USB"),("steamlink","Steam Link · Wi-Fi")):
            tk.Radiobutton(rail,variable=link,value=value,text=text,**style).pack(side="left",padx=(0,15))
        line(tr("OPTIONS POUR CETTE SESSION","OPTIONS FOR THIS SESSION"),accent,9,True)
        rows = [
            ("power",tr("Profil secteur haute performance, plafond CPU 3,6 GHz",
                        "High performance AC plan, 3.6 GHz CPU cap"), True),
            ("quiet",tr("Couper les notifications Windows","Mute Windows notifications"),True),
            ("capture",tr("Mode Jeu, pause des captures Windows et options NVIDIA",
                          "Game Mode, pause Windows capture and NVIDIA overlay options"),True),
            ("onedrive.exe",tr("Quitter OneDrive après synchronisation manuelle",
                               "Exit OneDrive after you finish syncing"),ONEDRIVE.is_file()),
            ("overwolf.exe",tr("Demander la fermeture d’Overwolf","Ask Overwolf to exit"),OVERWOLF.is_file()),
            ("studio",tr("Bloquer les nouveaux lancements d’Android Studio",
                         "Block new Android Studio launches"),
                       (Path(os.environ["ProgramFiles"]) / "Android/Android Studio/bin/studio64.exe").is_file()),
            ("cooler",tr("Cooler Boost automatique","Automatic Cooler Boost")+"  ·  "+MODEL,msi)]
        for flag,caption,available in rows:
            tk.Checkbutton(panel, text=caption, variable=flags[flag],
                           state="normal" if available else "disabled",**style).pack(anchor="w")
        line(tr("Les options grisées sont indisponibles. Lire le guide avant l’essai.",
                "Grey options are unavailable. Read the guide before testing."),"#b9c9dc",9)
        actions = tk.Frame(panel,bg=bg)
        actions.pack(fill="x",pady=(14,0))
        button(actions,tr("Activer","Start"),lambda: launch_session(link.get()),True).pack(side="left")
        button(actions,tr("Restaurer","Restore"),lambda: launch_session("restore")).pack(side="left",padx=8)
        if msi:
            button(actions,tr("Test ventilation","Fan test"),lambda: launch_session("testcooler")).pack(side="right")
    draw()
    root.mainloop()


def dispatch(argv):
    action = argv[0] if argv else "menu"
    if action not in {"menu","check","check-steamlink","start","steamlink","restore","testcooler"}:
        return 2
    if set(argv[1:]) - FLAGS:
        return 2
    OPTIONS.update(argv[1:])
    if action == "menu":
        menu()
        return 0
    if action in ("check","check-steamlink","start","steamlink"):
        issues = preflight(action in ("check-steamlink","steamlink"))
        if action.startswith("check"):
            print("ModeVR", VERSION, "| MSI Cooler Boost", "OK" if msi_supported() else "N/A")
            print("\n".join(issues) if issues else "OK")
            return int(bool(issues))
        if issues:
            notice("\n".join(issues), True)
            return 1
    if action == "testcooler" and (ct.windll.shell32.IsUserAnAdmin() or not msi_supported()):
        notice(tr("Option MSI indisponible.", "MSI option unavailable."), True)
        return 1
    start_logging()
    main(action)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(dispatch(sys.argv[1:]))
    except Exception:
        logging.exception("ModeVR Community")
        notice(tr("Erreur ModeVR. Consulte le guide et le journal ModeVR-Community.",
                  "ModeVR error. Check the guide and the ModeVR-Community log."), True)
        sys.exit(1)

