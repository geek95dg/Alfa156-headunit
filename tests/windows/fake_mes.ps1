# A stand-in for MES: a window with two parameters that follow the clock the
# same way as fake_usbpcap.py. "grid" is a .NET table that Windows UI
# Automation can read; "paint" only draws the text, so it has to be recognised;
# "area" also has small letters and a title that does not say MES.
param([ValidateSet('grid', 'paint', 'area')][string]$Mode)
Add-Type -AssemblyName System.Windows.Forms, System.Drawing
Add-Type -ReferencedAssemblies System.Windows.Forms, System.Drawing @'
public class SmoothPanel : System.Windows.Forms.Panel {
    public SmoothPanel() { DoubleBuffered = true; }
}
'@
$form = New-Object System.Windows.Forms.Form
$form.Text = if ($Mode -eq 'area') { 'Inny program' } else { 'Multiecuscan (test)' }
$form.StartPosition = 'Manual'
$form.Location = New-Object System.Drawing.Point 0, 0
$form.Size = New-Object System.Drawing.Size 560, 300
$size = if ($Mode -eq 'area') { 9 } else { 15 }
$font = New-Object System.Drawing.Font 'Arial', $size, ([System.Drawing.FontStyle]::Bold)
$script:rows = @(@('Obroty silnika', ''), @('Temperatura silnika', ''), @('Dawka paliwa', 'mg/w'))

function Update-Rows {
    $t = [DateTimeOffset]::UtcNow.ToUnixTimeMilliseconds() / 1000.0 - 0.3
    $rpm = [math]::Round((850 + 1500 * (1 + [math]::Sin($t / 3)) / 2) * 4) / 4
    $script:rows[0][1] = '{0:0} obr/min' -f $rpm
    $script:rows[1][1] = '{0:0} {1}C' -f [math]::Round(60 + 25 * [math]::Sin($t / 5)), [char]0xB0
}

if ($Mode -eq 'grid') {
    $view = New-Object System.Windows.Forms.DataGridView
    $view.AllowUserToAddRows = $false
    $view.RowHeadersVisible = $false
    [void]$view.Columns.Add((New-Object System.Windows.Forms.DataGridViewCheckBoxColumn))
    [void]$view.Columns.Add('name', 'Parametr')
    [void]$view.Columns.Add('value', 'Wartosc')
    $view.Columns[0].Width = 30
    $view.Columns[1].Width = 300
    $view.Columns[2].Width = 180
    $view.DefaultCellStyle.Font = $font
    $view.RowTemplate.Height = 40
    foreach ($row in $script:rows) { [void]$view.Rows.Add($false, $row[0], $row[1]) }
} else {
    $view = New-Object SmoothPanel
    $view.BackColor = 'White'
    $view.Add_Paint({
        for ($i = 0; $i -lt 3; $i++) {
            $_.Graphics.DrawString($script:rows[$i][0], $font, [System.Drawing.Brushes]::Navy, 40, 10 + 45 * $i)
            $_.Graphics.DrawString($script:rows[$i][1], $font, [System.Drawing.Brushes]::Navy, 350, 10 + 45 * $i)
        }
    })
}
$view.Dock = 'Fill'
$form.Controls.Add($view)
# A second, bigger window with MES in its title and no parameters
if ($Mode -ne 'area') {
    $other = New-Object System.Windows.Forms.Form
    $other.Text = 'Multiecuscan - pomoc'
    $other.StartPosition = 'Manual'
    $other.Location = New-Object System.Drawing.Point 0, 310
    $other.Size = New-Object System.Drawing.Size 660, 400
    $other.Show()
}
$timer = New-Object System.Windows.Forms.Timer
$timer.Interval = 250
$timer.Add_Tick({
    Update-Rows
    if ($Mode -eq 'grid') { 0, 1 | ForEach-Object { $view.Rows[$_].Cells[2].Value = $script:rows[$_][1] } }
    else { $view.Invalidate() }
})
$timer.Start()
[System.Windows.Forms.Application]::Run($form)
