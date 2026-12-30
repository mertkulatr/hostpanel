<?php
// Örnek ek özellikler: müşteri siparişte ya da hizmet sayfasındaki "Mevcut paketin özelliklerini değiştir" ile paketinin
// üzerine disk, veritabanı, FTP hesabı ve posta kutusu ekler. Hostpanel eklentisi ek_* anahtarlarını paketin hakkına ekler.
// Var olan seçeneklere ve fiyatlara dokunmaz; fiyatlar sonradan Yönetim > Yapılandırma seçenekleri sayfasından değiştirilir.
// FTP hakkı hiç girilmemiş web paketlerine veritabanı hakkı kadar FTP hakkı yazar.
// Kullanım: sudo -u www-data php ek-ozellikler.php /var/www/paymenter
$P = $argv[1] ?? '/var/www/paymenter';
require "$P/vendor/autoload.php";
$app = require "$P/bootstrap/app.php";
$app->make(Illuminate\Contracts\Console\Kernel::class)->bootstrap();
use App\Models\ConfigOption;
use App\Models\Product;
use Illuminate\Support\Facades\DB;
use Paymenter\Extensions\Servers\Hostpanel\Hostpanel;

const PARA = 'TRY';
// anahtar => [ad, açıklama, [ek miktar => [etiket, aylık fiyat (KDV hariç)]]]
$ekler = [
    'ek_disk_mb' => ['Ek web disk alanı', 'Paketinizdeki web disk alanının üzerine eklenir.',
        [5120 => ['+5 GB', 40], 10240 => ['+10 GB', 70], 25600 => ['+25 GB', 150]]],
    'ek_dbs' => ['Ek MySQL veritabanı', 'Paketinizdeki veritabanı hakkının üzerine eklenir.',
        [5 => ['+5 veritabanı', 25], 10 => ['+10 veritabanı', 40]]],
    'ek_ftp' => ['Ek FTP hesabı', 'Paketinizdeki FTP hesabı hakkının üzerine eklenir.',
        [5 => ['+5 FTP hesabı', 15], 10 => ['+10 FTP hesabı', 25]]],
    'ek_mailboxes' => ['Ek posta kutusu', 'Paketinizdeki posta kutusu hakkının üzerine eklenir; kutu başına kota paketinizdekiyle aynıdır.',
        [5 => ['+5 posta kutusu', 30], 10 => ['+10 posta kutusu', 50]]],
];
// dönem çarpanı: yıllıkta 2 ay, 2 yıllıkta 5 ay indirimli
$carpan = fn ($p) => match ($p->billing_unit . $p->billing_period) {
    'month1' => 1, 'year1' => 10, 'year2' => 19,
    default => match ($p->billing_unit) { 'month' => $p->billing_period, 'year' => 10 * $p->billing_period, default => null },
};

$urunler = Product::with(['plans.prices', 'server', 'settings'])->get()->filter(fn ($u) => in_array('web', Hostpanel::urunHizmetleri($u) ?? [], true));
if ($urunler->isEmpty()) {
    exit("Web içeren Hostpanel ürünü yok, bir şey yapılmadı.\n");
}
DB::transaction(function () use ($ekler, $urunler, $carpan) {
    foreach ($urunler as $u) {
        $db = $u->settings->firstWhere('key', 'max_dbs');
        if ($db && (int) $db->value > 0 && !$u->settings->firstWhere('key', 'max_ftp')) {
            $u->settings()->create(['key' => 'max_ftp', 'value' => $db->value, 'type' => $db->type]);
            echo "{$u->name}: FTP hesabı hakkı {$db->value}\n";
        }
    }
    // ürünlerde satılan dönemler ve para birimlerinin TRY'ye oranı (ürünün kendi fiyatından)
    $donemler = [];
    $oran = [PARA => 1.0];
    foreach ($urunler->flatMap->plans->where('type', 'recurring') as $p) {
        $donemler[$p->billing_unit . $p->billing_period] ??= $p;
        $try = (float) $p->prices->firstWhere('currency_code', PARA)?->price;
        foreach ($p->prices as $f) {
            if ($try > 0 && $f->price > 0) {
                $oran[$f->currency_code] ??= $f->price / $try;
            }
        }
    }
    $sira = 0;
    foreach ($ekler as $anahtar => [$ad, $aciklama, $secenekler]) {
        $sira += 10;
        if (ConfigOption::where('env_variable', $anahtar)->whereNull('parent_id')->exists()) {
            echo "$ad: zaten var, dokunulmadı\n";
            continue;
        }
        $o = ConfigOption::create(['name' => $ad, 'description' => $aciklama, 'env_variable' => $anahtar, 'type' => 'select',
            'sort' => $sira, 'hidden' => false, 'upgradable' => true]);
        $o->products()->attach($urunler->pluck('id'));
        $o->children()->create(['name' => 'Paketle gelen', 'env_variable' => '', 'sort' => 0, 'hidden' => false, 'upgradable' => false])
            ->plans()->create(['name' => 'Ücretsiz', 'type' => 'free']);
        $i = 0;
        foreach ($secenekler as $miktar => [$etiket, $aylik]) {
            $c = $o->children()->create(['name' => $etiket, 'env_variable' => (string) $miktar, 'sort' => ++$i, 'hidden' => false, 'upgradable' => false]);
            foreach (array_values($donemler) as $n => $p) {
                if (($k = $carpan($p)) === null) {
                    continue;
                }
                $yeni = $c->plans()->create(['name' => $p->name, 'type' => 'recurring', 'billing_period' => $p->billing_period, 'billing_unit' => $p->billing_unit, 'sort' => $n + 1]);
                foreach ($oran as $birim => $x) {
                    $yeni->prices()->create(['currency_code' => $birim, 'price' => round($aylik * $k * $x, 2)]);
                }
            }
        }
        echo "$ad: eklendi (" . $urunler->pluck('name')->implode(', ') . ")\n";
    }
});
