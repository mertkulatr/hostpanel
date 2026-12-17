<?php
// install.sh tarafından çağrılır (www-data ile): Hostpanel'in "Others" eklentilerini etkinleştirir ve yeni tablolarını oluşturur.
// Yönetici bir eklentiyi bilerek kapattıysa yeniden açmaz; yalnızca hiç kaydı olmayanları ekler. Tekrar çalıştırılabilir.
$P = $argv[1] ?? '/var/www/paymenter';
require "$P/vendor/autoload.php";
$app = require "$P/bootstrap/app.php";
$app->make(Illuminate\Contracts\Console\Kernel::class)->bootstrap();

use App\Helpers\ExtensionHelper;
use App\Models\Extension;

foreach (['SiteEditor', 'Yonetim', 'Yasal', 'Ekip'] as $ext) {
    $e = Extension::where('extension', $ext)->where('type', 'other')->first();
    if (!$e) {
        $e = Extension::create(['name' => $ext, 'extension' => $ext, 'type' => 'other', 'enabled' => true]);
        echo "eklenti etkin: $ext\n";
    }
    ExtensionHelper::call($e, 'installed', mayFail: true); // yeni migration varsa uygular
}
