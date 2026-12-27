// Compilé pour .NET Framework x86, comme les modules de ce portable.
// Seul ce programme demande des droits d'administration. Il ne lance rien
// et ne lit aucune commande dans un fichier, dans la session ou sur le réseau.
using System;
using System.Globalization;
using System.IO;
using System.IO.MemoryMappedFiles;
using System.Management;
using System.Reflection;
using System.Security.Cryptography;
using System.Threading;
using Microsoft.Win32;

[assembly: AssemblyTitle("Mode VR - Cooler Boost")]
[assembly: AssemblyDescription("Ventilation temporaire du MSI Sword 16 HX")]

internal sealed class CoolerBoost
{
    const string Root = @"C:\Program Files (x86)\MSI\MSI Center";
    readonly PropertyInfo boost;
    readonly MethodInfo speed;
    readonly MemoryMappedViewAccessor report;

    static Assembly Module(string name, string expected)
    {
        string path = Path.Combine(Root, name);
        using (var file = File.OpenRead(path))
        using (var sha = SHA256.Create())
        {
            if (BitConverter.ToString(sha.ComputeHash(file)).Replace("-", "") != expected)
                throw new InvalidDataException("Version MSI non validee");
            return Assembly.LoadFrom(path);
        }
    }

    CoolerBoost(MemoryMappedViewAccessor output)
    {
        report = output;
        if (Environment.Is64BitProcess || (string)Registry.GetValue(
                @"HKEY_LOCAL_MACHINE\HARDWARE\DESCRIPTION\System\BIOS",
                "SystemProductName", "") != "Sword 16 HX B14VGKG")
            throw new NotSupportedException();
        Environment.CurrentDirectory = Root;
        Module("CS_CommonAPI.dll", "6545D6C8DE00EA08DB587A2FF48318A077B3CD4FDA744DB3F9E7A0E121E794E5");
        Module("NamedPipeClientLib.dll", "FF257E732B0E71EDC4093F5CB3220EA4067F9A09CAC2048820CFD98D015DA031");
        var wmi = Module("MSIWMIACPI2.dll", "06DCCE44005D1DEA1A68A972F0474A7EF55675E8BA463ADB22B2F8DE8D9C12A6");
        Module("NB_Support.dll", "D47DC7337CE3B829C895A5F48EB2B14A5490ACB2442EEAA496F22726A3770AF4");
        var api = Module(@"Base Module\API_NB_Base Module.dll", "42E26C9BAFB596462572A63C2946F94F16078B93DC409BA246ACD3DFB63E6081");
        var library = wmi.GetType("MSIWMIACPI2.WmiAcpiLib2", true);
        var adapter = library.GetProperty("GlobalInstance").GetValue(null, null);
        if (Convert.ToInt32(library.GetField("WmiMajorVersion").GetValue(adapter)) != 2)
            throw new NotSupportedException();
        // Le module MSI peut renvoyer false lorsque l'accès WMI est refusé.
        // Vérifier l'accès réel, puis les vitesses avant toute modification.
        ((ManagementObject)library.GetProperty("MoClassInstance").GetValue(adapter, null)).Get();
        api.GetType("API_Base_Module.DataCenter", true)
           .GetField("_wmiAcpiLib2", BindingFlags.Static | BindingFlags.NonPublic)
           .SetValue(null, adapter);
        var fan = api.GetType("API_Base_Module.UserScenario", true);
        boost = fan.GetProperty("IsCoolerBoost");
        speed = fan.GetMethod("GetFanSpeed", Type.EmptyTypes);
    }

    bool Enabled
    {
        get { return (bool)boost.GetValue(null, null); }
        set { boost.SetValue(null, value, null); }
    }

    void ReadSpeeds(int offset)
    {
        string[] pair = ((string)speed.Invoke(null, null)).Split(';');
        if (pair.Length != 2) throw new InvalidDataException();
        for (int i = 0; i < 2; i++)
        {
            int rpm = Int32.Parse(pair[i].Replace("RPM", "").Trim(), CultureInfo.InvariantCulture);
            if (rpm < 0 || rpm > 15000) throw new InvalidDataException();
            report.Write(offset + 4*i, rpm);
        }
    }

    // Le mutex appartient au fil principal du profil. Windows le libère
    // également si le programme VR disparaît sans exécuter son finally.
    static bool Finished(Mutex lifetime, int timeout)
    {
        try { return lifetime.WaitOne(timeout); }
        catch (AbandonedMutexException) { return true; }
    }

    bool Restore()
    {
        for (int attempt = 0; attempt < 3; attempt++)
        {
            try
            {
                if (Enabled) Enabled = false;
                Thread.Sleep(500);
                ReadSpeeds(16);
                if (!Enabled) return true;
            }
            catch (Exception) { Thread.Sleep(400); }
        }
        return false;
    }

    int Run(Mutex lifetime, EventWaitHandle ready)
    {
        ReadSpeeds(0);
        if (Enabled) return 10;  // réglage personnel conservé
        if (Finished(lifetime, 0)) return 11;
        int result = 20;
        bool restored = false;
        try
        {
            Enabled = true;
            if (Finished(lifetime, 4500)) result = 11;
            else
            {
                ReadSpeeds(8);
                if (Enabled && report.ReadInt32(8) > 0 && report.ReadInt32(12) > 0)
                {
                    ready.Set();
                    Finished(lifetime, Timeout.Infinite); // aucun relevé en jeu
                    result = 0;
                }
            }
        }
        catch (Exception) { result = 20; }
        finally { restored = Restore(); }
        return restored ? result : 21;
    }

    static int Main(string[] args)
    {
        Guid id;
        if (args.Length != 1 || !Guid.TryParseExact(args[0], "N", out id)) return 30;
        string key = @"Local\ModeVR.Cooler." + id.ToString("N");
        try
        {
            using (var lifetime = Mutex.OpenExisting(key))
            using (var ready = EventWaitHandle.OpenExisting(key + ".ready"))
            using (var map = MemoryMappedFile.OpenExisting(key + ".rpm"))
            using (var output = map.CreateViewAccessor(0, 24))
            {
                if (Finished(lifetime, 0)) return 11;
                return new CoolerBoost(output).Run(lifetime, ready);
            }
        }
        catch (InvalidDataException) { return 31; }
        catch (FormatException) { return 32; }
        catch (UnauthorizedAccessException) { return 33; }
        catch (ManagementException) { return 34; }
        catch (NotSupportedException) { return 35; }
        catch (Exception) { return 36; }
    }
}
