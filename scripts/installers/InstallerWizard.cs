using System;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.IO.Compression;
using System.Net;
using System.Security.Cryptography;
using System.Text.RegularExpressions;
using System.Threading;
using System.Windows.Forms;

namespace JorwalNimSetup
{
    static class Program
    {
        [STAThread]
        static void Main()
        {
            Application.EnableVisualStyles();
            Application.SetCompatibleTextRenderingDefault(false);
            ServicePointManager.SecurityProtocol = (SecurityProtocolType)3072; // Tls12
            Application.Run(new InstallerForm());
        }
    }

    public class InstallerForm : Form
    {
        private const string ReleaseTag = "v2.3.0";
        private const int DefaultPort = 8000;
        private TextBox txtFolder;
        private Button btnBrowse;
        private Button btnInstall;
        private ProgressBar progressBar;
        private Label lblStatus;
        private TextBox txtLog;
        private CheckBox chkDesktopShortcut;
        private CheckBox chkLaunchAfter;

        private string defaultPath;

        public InstallerForm()
        {
            InitializeComponent();
        }

        private void InitializeComponent()
        {
            this.Text = "JORWAL NIM — Setup Wizard";
            this.Size = new Size(580, 480);
            this.FormBorderStyle = FormBorderStyle.FixedDialog;
            this.MaximizeBox = false;
            this.StartPosition = FormStartPosition.CenterScreen;
            this.BackColor = Color.FromArgb(24, 24, 27);
            this.ForeColor = Color.White;

            defaultPath = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.UserProfile), "jorwal-nim");

            // Header Banner
            Panel headerPanel = new Panel();
            headerPanel.Dock = DockStyle.Top;
            headerPanel.Height = 70;
            headerPanel.BackColor = Color.FromArgb(16, 185, 129); // Accent Emerald
            this.Controls.Add(headerPanel);

            Label lblTitle = new Label();
            lblTitle.Text = "JORWAL NIM Setup";
            lblTitle.Font = new Font("Segoe UI", 14, FontStyle.Bold);
            lblTitle.ForeColor = Color.White;
            lblTitle.Location = new Point(20, 12);
            lblTitle.AutoSize = true;
            headerPanel.Controls.Add(lblTitle);

            Label lblSub = new Label();
            lblSub.Text = "Autonomous AI Drug Discovery Platform — Autonomous Setup";
            lblSub.Font = new Font("Segoe UI", 9, FontStyle.Regular);
            lblSub.ForeColor = Color.FromArgb(240, 253, 244);
            lblSub.Location = new Point(22, 40);
            lblSub.AutoSize = true;
            headerPanel.Controls.Add(lblSub);

            // Folder Selection Label
            Label lblSelect = new Label();
            lblSelect.Text = "Destination Folder:";
            lblSelect.Font = new Font("Segoe UI", 9, FontStyle.Bold);
            lblSelect.Location = new Point(25, 90);
            lblSelect.AutoSize = true;
            this.Controls.Add(lblSelect);

            txtFolder = new TextBox();
            txtFolder.Location = new Point(25, 115);
            txtFolder.Size = new Size(410, 25);
            txtFolder.Font = new Font("Segoe UI", 9);
            txtFolder.Text = defaultPath;
            txtFolder.BackColor = Color.FromArgb(39, 39, 42);
            txtFolder.ForeColor = Color.White;
            this.Controls.Add(txtFolder);

            btnBrowse = new Button();
            btnBrowse.Text = "Browse...";
            btnBrowse.Location = new Point(445, 114);
            btnBrowse.Size = new Size(95, 27);
            btnBrowse.Font = new Font("Segoe UI", 9);
            btnBrowse.BackColor = Color.FromArgb(63, 63, 70);
            btnBrowse.ForeColor = Color.White;
            btnBrowse.FlatStyle = FlatStyle.Flat;
            btnBrowse.Click += BtnBrowse_Click;
            this.Controls.Add(btnBrowse);

            // Checkboxes
            chkDesktopShortcut = new CheckBox();
            chkDesktopShortcut.Text = "Create Desktop Shortcut";
            chkDesktopShortcut.Checked = true;
            chkDesktopShortcut.Location = new Point(25, 155);
            chkDesktopShortcut.AutoSize = true;
            this.Controls.Add(chkDesktopShortcut);

            chkLaunchAfter = new CheckBox();
            chkLaunchAfter.Text = "Launch Cockpit immediately after setup completes";
            chkLaunchAfter.Checked = true;
            chkLaunchAfter.Location = new Point(220, 155);
            chkLaunchAfter.AutoSize = true;
            this.Controls.Add(chkLaunchAfter);

            // Progress Bar
            progressBar = new ProgressBar();
            progressBar.Location = new Point(25, 190);
            progressBar.Size = new Size(515, 20);
            progressBar.Style = ProgressBarStyle.Continuous;
            this.Controls.Add(progressBar);

            lblStatus = new Label();
            lblStatus.Text = "Ready to install. Click 'Install' to begin.";
            lblStatus.Font = new Font("Segoe UI", 9, FontStyle.Italic);
            lblStatus.ForeColor = Color.FromArgb(161, 161, 170);
            lblStatus.Location = new Point(25, 218);
            lblStatus.Size = new Size(515, 20);
            this.Controls.Add(lblStatus);

            // Log Console
            txtLog = new TextBox();
            txtLog.Location = new Point(25, 245);
            txtLog.Size = new Size(515, 135);
            txtLog.Multiline = true;
            txtLog.ReadOnly = true;
            txtLog.ScrollBars = ScrollBars.Vertical;
            txtLog.BackColor = Color.FromArgb(15, 15, 18);
            txtLog.ForeColor = Color.FromArgb(52, 211, 153);
            txtLog.Font = new Font("Consolas", 8.5f);
            this.Controls.Add(txtLog);

            // Install Button
            btnInstall = new Button();
            btnInstall.Text = "Install & Launch";
            btnInstall.Location = new Point(395, 395);
            btnInstall.Size = new Size(145, 34);
            btnInstall.Font = new Font("Segoe UI", 10, FontStyle.Bold);
            btnInstall.BackColor = Color.FromArgb(16, 185, 129);
            btnInstall.ForeColor = Color.White;
            btnInstall.FlatStyle = FlatStyle.Flat;
            btnInstall.Click += BtnInstall_Click;
            this.Controls.Add(btnInstall);
        }

        private void BtnBrowse_Click(object sender, EventArgs e)
        {
            using (FolderBrowserDialog fbd = new FolderBrowserDialog())
            {
                fbd.Description = "Select Installation Directory for JORWAL NIM";
                fbd.SelectedPath = txtFolder.Text;
                if (fbd.ShowDialog() == DialogResult.OK)
                {
                    txtFolder.Text = fbd.SelectedPath;
                }
            }
        }

        private void Log(string msg)
        {
            if (this.InvokeRequired)
            {
                this.Invoke(new Action<string>(Log), msg);
                return;
            }
            txtLog.AppendText(msg + Environment.NewLine);
        }

        private void SetStatus(string msg, int progress)
        {
            if (this.InvokeRequired)
            {
                this.Invoke(new Action<string, int>(SetStatus), msg, progress);
                return;
            }
            lblStatus.Text = msg;
            if (progress >= 0 && progress <= 100)
            {
                progressBar.Value = progress;
            }
        }

        private static string ValidateAndNormalizeTargetDir(string rawDir)
        {
            if (string.IsNullOrWhiteSpace(rawDir))
            {
                throw new ArgumentException("Target installation folder cannot be empty.");
            }
            if (rawDir.IndexOfAny(Path.GetInvalidPathChars()) >= 0 || rawDir.IndexOfAny(new[] { '"', '&', '|', '<', '>', '^', '%', '!' }) >= 0)
            {
                throw new ArgumentException("Target installation folder contains unsupported path characters.");
            }
            return Path.GetFullPath(rawDir.Trim());
        }

        private static string ComputeFileSha256(string filePath)
        {
            using (FileStream fs = File.OpenRead(filePath))
            using (SHA256 sha = SHA256.Create())
            {
                byte[] hash = sha.ComputeHash(fs);
                return BitConverter.ToString(hash).Replace("-", "").ToLowerInvariant();
            }
        }

        private static void VerifyArchiveSha256(string zipPath, WebClient wc)
        {
            string actual = ComputeFileSha256(zipPath);
            string expected = Environment.GetEnvironmentVariable("BIONEMO_ARCHIVE_SHA256");
            if (string.IsNullOrWhiteSpace(expected))
            {
                string shaUrl = "https://github.com/Jorwalzzz/jorwal-labs/releases/download/" + ReleaseTag + "/SHA256SUMS.txt";
                string sumsContent = wc.DownloadString(shaUrl);
                string ver = ReleaseTag.TrimStart('v');
                foreach (string line in sumsContent.Split(new[] { '\r', '\n' }, StringSplitOptions.RemoveEmptyEntries))
                {
                    Match m = Regex.Match(line, @"^\s*([0-9a-fA-F]{64})\s+\*?(\S+)\s*$");
                    if (m.Success)
                    {
                        string fileName = m.Groups[2].Value;
                        if (fileName == "jorwal-labs-" + ReleaseTag + ".zip" ||
                            fileName == "jorwal-labs-" + ver + ".zip" ||
                            fileName == ReleaseTag + ".zip" ||
                            fileName == "bionemo.zip")
                        {
                            expected = m.Groups[1].Value;
                            break;
                        }
                    }
                }
            }
            if (string.IsNullOrWhiteSpace(expected))
            {
                throw new InvalidOperationException("Missing SHA-256 checksum entry in SHA256SUMS.txt for release " + ReleaseTag + ".");
            }
            if (!string.Equals(actual, expected.Trim().ToLowerInvariant(), StringComparison.Ordinal))
            {
                throw new InvalidOperationException("SHA-256 checksum mismatch for downloaded archive.");
            }
        }

        private void BtnInstall_Click(object sender, EventArgs e)
        {
            btnInstall.Enabled = false;
            btnBrowse.Enabled = false;
            txtFolder.Enabled = false;

            string targetDir;
            try
            {
                targetDir = ValidateAndNormalizeTargetDir(txtFolder.Text);
            }
            catch (Exception ex)
            {
                MessageBox.Show(ex.Message, "Invalid Folder", MessageBoxButtons.OK, MessageBoxIcon.Warning);
                btnInstall.Enabled = true;
                btnBrowse.Enabled = true;
                txtFolder.Enabled = true;
                return;
            }

            Thread t = new Thread(() => RunInstallation(targetDir));
            t.IsBackground = true;
            t.Start();
        }

        private void RunInstallation(string targetDir)
        {
            try
            {
                SetStatus("Creating target directory...", 10);
                Log("[1/6] Destination: " + targetDir);
                if (!Directory.Exists(targetDir))
                {
                    Directory.CreateDirectory(targetDir);
                }

                // Check if serve_cockpit.py is already present in targetDir or parent directory
                string servePy = Path.Combine(targetDir, "serve_cockpit.py");
                string parentServePy = Path.Combine(AppDomain.CurrentDomain.BaseDirectory, "..", "..", "serve_cockpit.py");
                if (!File.Exists(servePy) && File.Exists(parentServePy))
                {
                    targetDir = ValidateAndNormalizeTargetDir(Path.Combine(AppDomain.CurrentDomain.BaseDirectory, "..", ".."));
                    servePy = Path.Combine(targetDir, "serve_cockpit.py");
                    Log("[1/6] Detected local repository at: " + targetDir);
                }

                if (!File.Exists(servePy))
                {
                    SetStatus("Downloading JORWAL NIM release archive...", 25);
                    Log("[2/6] Fetching pinned release archive (" + ReleaseTag + ")...");
                    string zipPath = Path.Combine(Path.GetTempPath(), "jorwal-nim-" + ReleaseTag + ".zip");
                    string extractPath = Path.Combine(Path.GetTempPath(), "jorwal-nim-extract-" + ReleaseTag);

                    using (WebClient wc = new WebClient())
                    {
                        wc.DownloadFile("https://github.com/Jorwalzzz/jorwal-labs/archive/refs/tags/" + ReleaseTag + ".zip", zipPath);
                        VerifyArchiveSha256(zipPath, wc);
                    }

                    if (Directory.Exists(extractPath)) Directory.Delete(extractPath, true);
                    ZipFile.ExtractToDirectory(zipPath, extractPath);

                    string[] subDirs = Directory.GetDirectories(extractPath, "jorwal-labs-*");
                    if (subDirs.Length == 0)
                    {
                        throw new DirectoryNotFoundException("Expected jorwal-labs-* directory was not found inside release archive.");
                    }
                    string sourceDir = subDirs[0];

                    // Copy all files
                    CopyDirectory(sourceDir, targetDir);

                    // Cleanup temp
                    if (File.Exists(zipPath)) File.Delete(zipPath);
                    if (Directory.Exists(extractPath)) Directory.Delete(extractPath, true);
                    Log("[2/6] Files unpacked and SHA-256 verified.");
                }
                else
                {
                    Log("[2/6] Existing JORWAL NIM files detected in target folder.");
                }

                SetStatus("Configuring offline runtime environment...", 50);
                Log("[3/6] Setting up offline configuration (.env)...");
                string envFile = Path.Combine(targetDir, ".env");
                if (!File.Exists(envFile))
                {
                    File.WriteAllText(
                        envFile,
                        "HOST=127.0.0.1\nPORT=" + DefaultPort + "\nUSE_MOCK=true\nDISABLE_TRIAL_LIMIT=true\nNVIDIA_API_KEY=\n"
                    );
                    Log("      Created .env with zero-cost Mock Mode enabled.");
                }

                SetStatus("Executing automated setup & dependency bootstrap...", 75);
                Log("[4/6] Bootstrapping Python & dependencies via install.bat...");

                string installBat = Path.Combine(targetDir, "install.bat");
                if (!File.Exists(installBat))
                {
                    installBat = Path.Combine(targetDir, "scripts", "installers", "install.bat");
                }
                if (!File.Exists(installBat))
                {
                    throw new FileNotFoundException("Required installer script install.bat was not found.", installBat);
                }

                string safeInstallBat = Path.GetFullPath(installBat);
                ProcessStartInfo psi = new ProcessStartInfo();
                psi.FileName = "cmd.exe";
                psi.Arguments = "/d /c \"\"" + safeInstallBat.Replace("\"", "\\\"") + "\" --setup-wizard\"";
                psi.WorkingDirectory = targetDir;
                psi.CreateNoWindow = true;
                psi.UseShellExecute = false;
                psi.RedirectStandardOutput = true;
                psi.RedirectStandardError = true;

                using (Process proc = Process.Start(psi))
                {
                    proc.OutputDataReceived += (s, ev) => { if (ev.Data != null) Log("  " + ev.Data); };
                    proc.ErrorDataReceived += (s, ev) => { if (ev.Data != null) Log("  " + ev.Data); };
                    proc.BeginOutputReadLine();
                    proc.BeginErrorReadLine();
                    proc.WaitForExit();
                    if (proc.ExitCode != 0)
                    {
                        throw new InvalidOperationException("install.bat exited with code " + proc.ExitCode);
                    }
                }

                SetStatus("Creating shortcuts...", 90);
                Log("[5/6] Finalizing shortcuts...");
                string runBat = Path.Combine(targetDir, "run.bat");

                if (chkDesktopShortcut.Checked)
                {
                    try
                    {
                        string desktopPath = Environment.GetFolderPath(Environment.SpecialFolder.DesktopDirectory);
                        string shortcutPath = Path.Combine(desktopPath, "JORWAL NIM Cockpit.url");
                        using (StreamWriter writer = new StreamWriter(shortcutPath))
                        {
                            writer.WriteLine("[InternetShortcut]");
                            writer.WriteLine("URL=http://127.0.0.1:" + DefaultPort + "/cockpit.html");
                            writer.WriteLine("IconIndex=0");
                        }
                        Log("      Created Desktop link: JORWAL NIM Cockpit.url");
                    }
                    catch (Exception ex)
                    {
                        Log("      Shortcut error: " + ex.Message);
                    }
                }

                SetStatus("Installation Complete!", 100);
                Log("[6/6] Setup completed successfully!");

                if (chkLaunchAfter.Checked)
                {
                    if (!File.Exists(runBat))
                    {
                        throw new FileNotFoundException("Launcher script run.bat was not found.", runBat);
                    }
                    Log("Launching JORWAL NIM Cockpit in browser...");
                    Process.Start(new ProcessStartInfo
                    {
                        FileName = runBat,
                        WorkingDirectory = targetDir,
                        UseShellExecute = true
                    });
                }

                this.Invoke(new Action(() =>
                {
                    MessageBox.Show(this, "JORWAL NIM has been successfully installed and configured!\n\nLocation: " + targetDir, "Installation Complete", MessageBoxButtons.OK, MessageBoxIcon.Information);
                    this.Close();
                }));
            }
            catch (Exception ex)
            {
                Log("[ERROR] " + ex.ToString());
                SetStatus("Error during setup: " + ex.Message, 0);
                this.Invoke(new Action(() =>
                {
                    MessageBox.Show(this, "An error occurred during installation:\n\n" + ex.Message, "Setup Error", MessageBoxButtons.OK, MessageBoxIcon.Error);
                    btnInstall.Enabled = true;
                    btnBrowse.Enabled = true;
                    txtFolder.Enabled = true;
                }));
            }
        }

        private static void CopyDirectory(string sourceDir, string targetDir)
        {
            string normalizedSource = Path.GetFullPath(sourceDir).TrimEnd(Path.DirectorySeparatorChar, Path.AltDirectorySeparatorChar);
            int prefixLen = normalizedSource.Length + 1;
            foreach (string dir in Directory.GetDirectories(normalizedSource, "*", SearchOption.AllDirectories))
            {
                string rel = dir.Substring(prefixLen);
                Directory.CreateDirectory(Path.Combine(targetDir, rel));
            }
            foreach (string file in Directory.GetFiles(normalizedSource, "*.*", SearchOption.AllDirectories))
            {
                string rel = file.Substring(prefixLen);
                string dest = Path.Combine(targetDir, rel);
                string destParent = Path.GetDirectoryName(dest);
                if (!string.IsNullOrEmpty(destParent)) Directory.CreateDirectory(destParent);
                File.Copy(file, dest, true);
            }
        }
    }
}
