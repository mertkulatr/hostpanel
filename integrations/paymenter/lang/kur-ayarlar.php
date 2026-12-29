<?php
// kur.sh tarafından çağrılır (www-data ile): Hostpanel teması, Türkçe, TL, eklentiler ve isteğe bağlı Hostpanel sunucusu.
// Ortam: PM_URL, PM_FIRMA, PM_YENI (1 = ilk kurulum), HP_URL, HP_KEY.
// İlk kurulumda varsayılanları yazar; güncellemede yalnızca eksik olanları ekler, yöneticinin değiştirdiği ayarlara dokunmaz.
$P = $argv[1] ?? '/var/www/paymenter';
require "$P/vendor/autoload.php";
$app = require "$P/bootstrap/app.php";
$app->make(Illuminate\Contracts\Console\Kernel::class)->bootstrap();

use App\Helpers\ExtensionHelper;
use App\Models\Currency;
use App\Models\Extension;
use App\Models\Setting;

$yeni = getenv('PM_YENI') === '1';
$url = rtrim((string) getenv('PM_URL'), '/');

function ayar(string $k, $v, string $type = 'string', bool $zorla = false): void
{
    $row = Setting::where('key', $k)->whereNull('settingable_type')->first();
    if ($row && !$zorla) {
        return;
    }
    $row ? $row->update(['value' => $v]) : Setting::create(['key' => $k, 'value' => $v, 'type' => $type]);
    echo "   ayar $k = " . (is_string($v) ? $v : json_encode($v)) . "\n";
}

// para birimi: TL
if (!Currency::where('code', 'TRY')->exists()) {
    Currency::create(['code' => 'TRY', 'name' => 'Türk Lirası', 'prefix' => null, 'suffix' => ' ₺', 'format' => '1.000,00']);
    echo "   para birimi TRY eklendi\n";
}

// Paymenter'ın kendi güncellemesi temayı her seferinde 'default' yapar: o durumda da geri alınır, başka bir tema seçilmişse dokunulmaz
ayar('theme', 'hostpanel', 'string', $yeni || Setting::where('key', 'theme')->whereNull('settingable_type')->value('value') === 'default');
ayar('app_language', 'tr', 'string', $yeni);
ayar('timezone', 'Europe/Istanbul', 'string', $yeni);
ayar('default_currency', 'TRY', 'string', $yeni);
if ($yeni) {
    ayar('company_name', getenv('PM_FIRMA') ?: 'Hostpanel', 'string', true);
}
if ($url !== '') {
    ayar('app_url', $url, 'string', true); // SSL sonrası https adresi
}

// eklentiler: Site düzenleyici ve Türkçe yönetim etkin (tablolar installed() ile oluşur)
foreach (['SiteEditor' => 'Site düzenleyici', 'Yonetim' => 'Türkçe yönetim', 'Yasal' => 'Yasal metinler', 'Ekip' => 'Ekip çalışma alanı'] as $ext => $ad) {
    $e = Extension::where('extension', $ext)->where('type', 'other')->first();
    if (!$e) {
        $e = Extension::create(['name' => $ext, 'extension' => $ext, 'type' => 'other', 'enabled' => true]);
        ExtensionHelper::call($e, 'installed', mayFail: true);
        echo "   eklenti etkin: $ad\n";
    } else {
        ExtensionHelper::call($e, 'installed', mayFail: true); // yeni tablo/migration varsa uygular
    }
}

// Hostpanel sunucusu (adres + API anahtarı verildiyse)
$hpUrl = rtrim((string) getenv('HP_URL'), '/');
$hpKey = (string) getenv('HP_KEY');
if ($hpUrl !== '' && $hpKey !== '') {
    $s = Extension::where('extension', 'Hostpanel')->where('type', 'server')->first()
        ?? Extension::create(['name' => 'Hostpanel', 'extension' => 'Hostpanel', 'type' => 'server', 'enabled' => true]);
    foreach (['host' => [$hpUrl, false], 'api_key' => [$hpKey, true]] as $k => [$v, $enc]) {
        Setting::updateOrCreate(
            ['settingable_type' => App\Models\Server::class, 'settingable_id' => $s->id, 'key' => $k],
            ['value' => $v, 'type' => 'string', 'encrypted' => $enc]
        );
    }
    $test = ExtensionHelper::call(App\Models\Server::find($s->id), 'testConfig', mayFail: true);
    echo $test === true ? "   Hostpanel bağlantısı çalışıyor ($hpUrl)\n" : "   UYARI: Hostpanel bağlantısı denenemedi: " . (is_string($test) ? $test : 'yanıt yok') . "\n";
}

// açılmış hizmetler bulundukları sunucuya sabitlenir (ürünün sunucusu sonradan değişebilir)
if (class_exists(\Paymenter\Extensions\Servers\Hostpanel\Hostpanel::class) && ($n = \Paymenter\Extensions\Servers\Hostpanel\Hostpanel::hizmetleriSabitle())) {
    echo "   $n hizmet bulunduğu Hostpanel sunucusuna sabitlendi\n";
}

// Döviz kurları (USD/EUR fiyatları TL'den): ilk kurulumda bir kez denenir, sonra her gün otomatik
if (!Currency::where('code', 'USD')->exists() && class_exists(\Paymenter\Extensions\Others\Yonetim\Kur::class)) {
    try {
        $r = \Paymenter\Extensions\Others\Yonetim\Kur::guncelle(true);
        echo "   döviz kurları: 1 USD = {$r['kurlar']['USD']} TL\n";
    } catch (\Throwable $e) {
        echo "   UYARI: döviz kurları alınamadı ({$e->getMessage()}); Yönetim > Döviz kurları sayfasından güncelleyin\n";
    }
}

Illuminate\Support\Facades\Cache::flush();
