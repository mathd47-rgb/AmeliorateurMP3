// Lanceur « Installer.exe » de l'édition hors ligne de l'Améliorateur MP3.
// 1. Si des packs de carte graphique téléchargés à part sont trouvés (à côté de Installer.exe, dans le dossier
//    parent ou dans Téléchargements) : AmeliorateurMP3_Pack_<Nom>.zip, ou découpés en .zip.001, .zip.002…,
//    ils sont réassemblés et décompressés dans « donnees ».
// 2. Il lance l'installateur (donnees\app\installer.ps1) avec les paquets du dossier « donnees » voisin,
//    vers %LOCALAPPDATA%\Programs\AmeliorateurMP3. Aucun droit administrateur n'est demandé.
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.IO.Compression;
using System.Windows.Forms;

[assembly: System.Reflection.AssemblyTitle("Améliorateur MP3 - Installation")]
[assembly: System.Reflection.AssemblyProduct("Améliorateur MP3")]
[assembly: System.Reflection.AssemblyVersion("1.1.0.0")]

static class Lanceur
{
    const string Prefixe = "AmeliorateurMP3_Pack_";

    [STAThread]
    static int Main()
    {
        Console.OutputEncoding = System.Text.Encoding.UTF8;
        string dir = AppDomain.CurrentDomain.BaseDirectory;
        string data = Path.Combine(dir, "donnees");
        string ps1 = Path.Combine(data, "app", "installer.ps1");
        if (!File.Exists(ps1))
        {
            MessageBox.Show("Le dossier « donnees » est introuvable à côté de Installer.exe.\n\n" +
                            "Si vous avez téléchargé un fichier .zip : faites d'abord un clic droit dessus › " +
                            "« Extraire tout… », puis lancez Installer.exe depuis le dossier extrait.\n\n" +
                            "Gardez toujours Installer.exe et le dossier « donnees » ensemble.",
                            "Améliorateur MP3", MessageBoxButtons.OK, MessageBoxIcon.Warning);
            return 1;
        }
        try { InstallerPacks(dir, data); }
        catch (Exception e) { Console.WriteLine("Packs de carte graphique : " + e.Message); }
        if (Environment.GetEnvironmentVariable("AMP3_PACKS_SEULEMENT") == "1") return 0;   // essais : packs seulement

        string dest = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
                                   "Programs", "AmeliorateurMP3");
        string ps = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.System),
                                 "WindowsPowerShell", "v1.0", "powershell.exe");
        var psi = new ProcessStartInfo(ps, "-NoProfile -ExecutionPolicy Bypass -File \"" + ps1 + "\" -Paquets \"" +
                                       data + "\" -Destination \"" + dest + "\"");
        psi.UseShellExecute = false;
        psi.WorkingDirectory = data;
        try
        {
            using (var p = Process.Start(psi))
            {
                p.WaitForExit();
                return p.ExitCode;
            }
        }
        catch (Exception e)
        {
            MessageBox.Show("L'installation n'a pas pu démarrer :\n" + e.Message, "Améliorateur MP3",
                            MessageBoxButtons.OK, MessageBoxIcon.Error);
            return 2;
        }
    }

    // Cherche les packs, vérifie qu'aucune partie ne manque, les réassemble et les décompresse.
    static void InstallerPacks(string dir, string data)
    {
        var dossiers = new List<string> { dir };
        try { dossiers.Add(Directory.GetParent(dir.TrimEnd('\\')).FullName); } catch { }
        dossiers.Add(Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.UserProfile), "Downloads"));

        var vus = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
        foreach (string d in dossiers)
        {
            if (!Directory.Exists(d)) continue;
            foreach (string f in Directory.GetFiles(d, Prefixe + "*.zip*"))
            {
                string nomFichier = Path.GetFileName(f);
                int i = nomFichier.IndexOf(".zip", StringComparison.OrdinalIgnoreCase);
                string nom = nomFichier.Substring(Prefixe.Length, i - Prefixe.Length);
                if (nom.Length == 0 || vus.Contains(nom)) continue;
                vus.Add(nom);
                string marque = Path.Combine(data, "roues", nom.ToLowerInvariant(), "pack_complet.txt");
                if (File.Exists(marque)) continue;

                var parties = new List<string>();
                string entier = Path.Combine(d, Prefixe + nom + ".zip");
                if (File.Exists(entier)) parties.Add(entier);
                else
                {
                    for (int n = 1; File.Exists(Path.Combine(d, Prefixe + nom + ".zip." + n.ToString("000"))); n++)
                        parties.Add(Path.Combine(d, Prefixe + nom + ".zip." + n.ToString("000")));
                }
                if (parties.Count == 0)
                {
                    Console.WriteLine("Pack « " + nom + " » : la partie 001 manque, ignoré.");
                    continue;
                }
                Console.WriteLine("Pack « " + nom + " » trouvé (" + parties.Count + " partie(s)) : décompression…");
                try { Decompresser(parties, data); File.WriteAllText(marque, "ok"); Console.WriteLine("    OK"); }
                catch (Exception e)
                {
                    Console.WriteLine("    Pack « " + nom + " » incomplet ou abîmé (" + e.Message + ").");
                    Console.WriteLine("    Retéléchargez toutes ses parties. L'installation continue sans lui.");
                }
            }
        }
    }

    static void Decompresser(List<string> parties, string data)
    {
        string tmp = null;
        string zip = parties[0];
        if (parties.Count > 1)
        {
            tmp = Path.Combine(data, "pack_assemblage.tmp");
            using (var sortie = File.Create(tmp))
                foreach (string p in parties)
                    using (var entree = File.OpenRead(p)) entree.CopyTo(sortie, 1 << 20);
            zip = tmp;
        }
        try
        {
            string racine = Path.GetFullPath(data).TrimEnd('\\') + "\\";
            using (ZipArchive a = ZipFile.OpenRead(zip))
                foreach (ZipArchiveEntry e in a.Entries)
                {
                    string cible = Path.GetFullPath(Path.Combine(data, e.FullName));
                    if (!cible.StartsWith(racine, StringComparison.OrdinalIgnoreCase)) continue;   // chemin hors du dossier : refusé
                    if (e.FullName.EndsWith("/")) { Directory.CreateDirectory(cible); continue; }
                    Directory.CreateDirectory(Path.GetDirectoryName(cible));
                    e.ExtractToFile(cible, true);
                }
        }
        finally { if (tmp != null) File.Delete(tmp); }
    }
}
