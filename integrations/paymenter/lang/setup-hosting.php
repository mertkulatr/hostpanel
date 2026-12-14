<?php
// Hosting firması varsayılanları (bir kez; yalnızca Paymenter'ın kendi varsayılanı duruyorsa değiştirir):
// destek departmanları + departman rolleri, KDV %20 (fiyata eklenir), proforma fatura, yenileme faturası 30 gün önce.
// Kullanım: sudo -u www-data php setup-hosting.php /var/www/paymenter
$P = $argv[1] ?? '/var/www/paymenter';
require "$P/vendor/autoload.php";
$app = require "$P/bootstrap/app.php";
$app->make(Illuminate\Contracts\Console\Kernel::class)->bootstrap();
use App\Models\Role;
use App\Models\Setting;
use App\Models\TaxRate;
use Illuminate\Support\Facades\DB;

$deps = ['Hosting Satış', 'Web Destek', 'Mail Destek', 'Öneri - Teşekkür'];
function cur($k) { return Setting::where('key', $k)->whereNull('settingable_type')->value('value'); }
function put($k, $v, $type = 'string') {
    $val = is_array($v) ? json_encode($v, JSON_UNESCAPED_UNICODE) : $v;
    $row = Setting::where('key', $k)->whereNull('settingable_type')->first();
    $row ? $row->update(['value' => $val]) : Setting::create(['key' => $k, 'value' => $val, 'type' => $type]);
    echo "ayar $k = " . (is_array($v) ? json_encode($v, JSON_UNESCAPED_UNICODE) : $v) . "\n";
}
$old = json_decode((string) cur('ticket_departments'), true) ?: [];
if (!$old || array_diff($old, ['Support', 'Sales']) === []) {
    put('ticket_departments', $deps, 'array');
    DB::table('tickets')->where('department', 'Sales')->update(['department' => 'Hosting Satış']);
    DB::table('tickets')->where('department', 'Support')->update(['department' => 'Web Destek']);
}
// departman rolleri: rol adı = departman adı -> "Departman talepleri" sayfasında o departman öne alınır
$staff = ['admin.tickets.viewAny', 'admin.tickets.update', 'admin.tickets.create', 'admin.users.viewAny', 'admin.services.viewAny', 'admin.invoices.viewAny', 'admin.orders.viewAny'];
foreach (['Hosting Satış', 'Web Destek', 'Mail Destek'] as $r) {
    if (!Role::where('name', $r)->exists()) { Role::create(['name' => $r, 'permissions' => $staff]); echo "rol $r\n"; }
}
if (cur('tax_enabled') !== '1' && !TaxRate::exists()) {
    TaxRate::create(['name' => 'KDV', 'rate' => 20, 'country' => 'all']);
    put('tax_enabled', '1', 'boolean');
    put('tax_type', 'exclusive');
}
if (cur('invoice_proforma') !== '1') { put('invoice_proforma', '1', 'boolean'); }
if ((int) cur('cronjob_invoice') <= 7) { put('cronjob_invoice', '30', 'integer'); }
if ((int) cur('cronjob_invoice_reminder') <= 3) { put('cronjob_invoice_reminder', '7', 'integer'); }
// yanıtlanan talep müşteriden 3 gün ses gelmezse kapanır (müşteri yazınca yeniden açılır)
if ((int) cur('cronjob_close_ticket') === 0 || (int) cur('cronjob_close_ticket') === 7) { put('cronjob_close_ticket', '3', 'integer'); }
// süresi biten hizmet hemen askıya alınır (varsayılan 2 gün gecikme), ödeme gelince otomatik açılır
if (cur('cronjob_order_suspend') === null || (int) cur('cronjob_order_suspend') === 2) { put('cronjob_order_suspend', '0', 'integer'); }
Illuminate\Support\Facades\Cache::flush();
