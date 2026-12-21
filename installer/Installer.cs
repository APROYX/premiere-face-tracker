using System;
using System.Drawing;
using System.IO;
using System.IO.Compression;
using System.Reflection;
using System.Threading.Tasks;
using System.Windows.Forms;
using Microsoft.Win32;

namespace FaceTrackerSetup
{
    public class InstallerForm : Form
    {
        private readonly string installDir;
        private readonly Label lblStatus;
        private readonly ProgressBar progress;
        private readonly Button btnInstall;
        private readonly Button btnUninstall;
        private readonly Label lblPath;
        private bool installedThisSession = false;

        public InstallerForm()
        {
            installDir = Path.Combine(
                Environment.GetFolderPath(Environment.SpecialFolder.ApplicationData),
                "Adobe", "CEP", "extensions", "FaceTracker"
            );

            Text = "Face Tracker for Premiere Pro — Setup";
            try { Icon = Icon.ExtractAssociatedIcon(Application.ExecutablePath); } catch { }
            ClientSize = new Size(460, 270);
            FormBorderStyle = FormBorderStyle.FixedDialog;
            MaximizeBox = false;
            StartPosition = FormStartPosition.CenterScreen;
            BackColor = Color.FromArgb(24, 24, 27);
            ForeColor = Color.FromArgb(236, 236, 241);
            Font = new Font("Segoe UI", 9.5f);

            var title = new Label
            {
                Text = "Face Tracker for Adobe Premiere Pro",
                Font = new Font("Segoe UI", 13.5f, FontStyle.Bold),
                ForeColor = Color.White,
                Location = new Point(24, 22),
                AutoSize = true
            };

            var subtitle = new Label
            {
                Text = "v2.1.0 · Local MediaPipe Face Landmarker · Zero Python Required",
                Font = new Font("Segoe UI", 9f),
                ForeColor = Color.FromArgb(147, 147, 163),
                Location = new Point(26, 50),
                AutoSize = true
            };

            var divider = new Panel
            {
                BackColor = Color.FromArgb(51, 51, 60),
                Location = new Point(24, 78),
                Size = new Size(412, 1)
            };

            lblPath = new Label
            {
                Text = "Install location:\n" + installDir,
                Font = new Font("Segoe UI", 8.5f),
                ForeColor = Color.FromArgb(165, 165, 180),
                Location = new Point(24, 92),
                Size = new Size(412, 38)
            };

            progress = new ProgressBar
            {
                Location = new Point(24, 142),
                Size = new Size(412, 16),
                Style = ProgressBarStyle.Continuous,
                Maximum = 100
            };

            lblStatus = new Label
            {
                Text = Directory.Exists(installDir)
                    ? "Existing installation detected. Click Install to update or Uninstall to remove."
                    : "Ready to install. No admin rights or Python required.",
                Font = new Font("Segoe UI", 9f),
                ForeColor = Color.FromArgb(180, 180, 195),
                Location = new Point(24, 166),
                Size = new Size(412, 36)
            };

            btnInstall = new Button
            {
                Text = Directory.Exists(installDir) ? "Update / Reinstall" : "Install Plugin",
                Location = new Point(24, 212),
                Size = new Size(275, 36),
                FlatStyle = FlatStyle.Flat,
                BackColor = Color.FromArgb(37, 99, 235),
                ForeColor = Color.White,
                Font = new Font("Segoe UI", 9.5f, FontStyle.Bold),
                Cursor = Cursors.Hand
            };
            btnInstall.FlatAppearance.BorderSize = 0;
            btnInstall.Click += async (s, e) =>
            {
                if (installedThisSession) { Close(); return; }
                await DoInstall();
            };

            btnUninstall = new Button
            {
                Text = "Uninstall",
                Location = new Point(311, 212),
                Size = new Size(125, 36),
                FlatStyle = FlatStyle.Flat,
                BackColor = Color.FromArgb(42, 42, 49),
                ForeColor = Color.FromArgb(248, 113, 113),
                Font = new Font("Segoe UI", 9.5f, FontStyle.Bold),
                Cursor = Cursors.Hand,
                Enabled = Directory.Exists(installDir)
            };
            btnUninstall.FlatAppearance.BorderColor = Color.FromArgb(75, 48, 52);
            btnUninstall.Click += async (s, e) => await DoUninstall();

            Controls.AddRange(new Control[] { title, subtitle, divider, lblPath, progress, lblStatus, btnInstall, btnUninstall });
        }

        private void SetUiState(bool busy)
        {
            btnInstall.Enabled = !busy;
            btnUninstall.Enabled = !busy && Directory.Exists(installDir);
        }

        private void UpdateStatus(string msg, int pct, Color? color = null)
        {
            if (InvokeRequired)
            {
                Invoke(new Action(() => UpdateStatus(msg, pct, color)));
                return;
            }
            lblStatus.Text = msg;
            lblStatus.ForeColor = color ?? Color.FromArgb(180, 180, 195);
            if (pct >= 0 && pct <= 100) progress.Value = pct;
        }

        private async Task DoInstall()
        {
            SetUiState(true);
            try
            {
                await Task.Run(() =>
                {
                    UpdateStatus("Preparing installation folder...", 10);
                    if (Directory.Exists(installDir))
                    {
                        Directory.Delete(installDir, true);
                    }
                    Directory.CreateDirectory(installDir);

                    UpdateStatus("Extracting Face Tracker & local MediaPipe engine...", 30);
                    var asm = Assembly.GetExecutingAssembly();
                    using (var stream = asm.GetManifestResourceStream("FaceTracker.payload.zip"))
                    {
                        if (stream == null) throw new Exception("Embedded plugin payload not found.");
                        using (var archive = new ZipArchive(stream, ZipArchiveMode.Read))
                        {
                            int total = Math.Max(1, archive.Entries.Count);
                            int done = 0;
                            foreach (var entry in archive.Entries)
                            {
                                string destPath = Path.GetFullPath(Path.Combine(installDir, entry.FullName));
                                if (string.IsNullOrEmpty(entry.Name))
                                {
                                    Directory.CreateDirectory(destPath);
                                }
                                else
                                {
                                    Directory.CreateDirectory(Path.GetDirectoryName(destPath));
                                    entry.ExtractToFile(destPath, true);
                                }
                                done++;
                                if (done % 15 == 0 || done == total)
                                {
                                    int pct = 30 + (int)((done * 60.0) / total);
                                    UpdateStatus("Extracting files (" + done + "/" + total + ")...", pct);
                                }
                            }
                        }
                    }

                    UpdateStatus("Enabling Adobe CEP PlayerDebugMode (CSXS 9-12)...", 94);
                    for (int ver = 9; ver <= 12; ver++)
                    {
                        using (var key = Registry.CurrentUser.CreateSubKey(@"Software\Adobe\CSXS." + ver))
                        {
                            if (key != null) key.SetValue("PlayerDebugMode", "1", RegistryValueKind.String);
                        }
                    }
                });

                UpdateStatus("Installed! Restart Premiere Pro -> Window -> Extensions -> Face Tracker.", 100, Color.FromArgb(52, 211, 153));
                installedThisSession = true;
                btnInstall.Text = "OK";
                btnInstall.BackColor = Color.FromArgb(16, 185, 129);
                btnUninstall.Visible = false;
                btnInstall.Width = 412;
            }
            catch (Exception ex)
            {
                UpdateStatus("Install failed: " + ex.Message, 0, Color.FromArgb(248, 113, 113));
            }
            finally
            {
                SetUiState(false);
            }
        }

        private async Task DoUninstall()
        {
            SetUiState(true);
            try
            {
                await Task.Run(() =>
                {
                    UpdateStatus("Removing Face Tracker plugin...", 50);
                    if (Directory.Exists(installDir))
                    {
                        Directory.Delete(installDir, true);
                    }
                });
                UpdateStatus("Uninstalled cleanly from Premiere Pro.", 100, Color.FromArgb(52, 211, 153));
                btnInstall.Text = "Install Plugin";
            }
            catch (Exception ex)
            {
                UpdateStatus("Uninstall failed: " + ex.Message, 0, Color.FromArgb(248, 113, 113));
            }
            finally
            {
                SetUiState(false);
            }
        }

        [STAThread]
        public static void Main()
        {
            Application.EnableVisualStyles();
            Application.SetCompatibleTextRenderingDefault(false);
            Application.Run(new InstallerForm());
        }
    }
}
