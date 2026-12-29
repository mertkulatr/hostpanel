<?php

namespace Paymenter\Extensions\Servers\Hostpanel\Admin\Pages;

use App\Models\Server;
use App\Models\Service;
use Filament\Notifications\Notification;
use Filament\Pages\Page;
use Illuminate\Support\Facades\Auth;
use Paymenter\Extensions\Servers\Hostpanel\Hostpanel;

/**
 * İki Hostpanel birleştirildikten sonra müşterileri yeni sunucudaki hesaplarına bağlar. Veriyi taşımaz (onu Hostpanel'in
 * "Sunucu aktarımı" sayfası yapar); yalnızca verisi yeni sunucuya tam gelmiş hizmetlerin adresini değiştirir.
 */
class SunucuTasima extends Page
{
    protected string $view = 'hostpanel::sunucu-tasima';

    protected static ?string $slug = 'sunucu-tasima';

    protected static ?string $title = 'Sunucu taşıma';

    protected static ?string $navigationLabel = 'Sunucu taşıma';

    protected static string|\BackedEnum|null $navigationIcon = 'ri-arrow-left-right-line';

    protected static string|\UnitEnum|null $navigationGroup = 'Configuration';

    protected static ?int $navigationSort = 6;

    public $eski = '';

    public $yeni = '';

    public bool $kapat = true;

    /** @var array<int, array{id: int, ad: string, musteri: string, eski: string, yeni: ?string, durum: string, not: string}>|null */
    #[\Livewire\Attributes\Locked]
    public ?array $satirlar = null;

    public ?string $hata = null;

    public array $uyarilar = [];

    public static function canAccess(): bool
    {
        $u = Auth::user();

        return $u && $u->hasPermission('admin.settings.update') && $u->hasPermission('admin.services.update');
    }

    public static function sunucular()
    {
        return Server::where('extension', 'Hostpanel')->orderBy('id')->get();
    }

    public function updated($alan): void
    {
        if (in_array($alan, ['eski', 'yeni'], true)) {
            $this->satirlar = null;
            $this->hata = null;
            $this->uyarilar = [];
        }
    }

    /** @return array{0: Server, 1: Server} */
    private function secim(): array
    {
        $a = Server::where('extension', 'Hostpanel')->find((int) $this->eski);
        $b = Server::where('extension', 'Hostpanel')->find((int) $this->yeni);
        if (!$a || !$b || $a->id === $b->id) {
            throw new \RuntimeException('İki farklı sunucu seçin.');
        }

        return [$a, $b];
    }

    public function denetle(): void
    {
        abort_unless(static::canAccess(), 403);
        $this->hata = null;
        $this->satirlar = null;
        try {
            [$a, $b] = $this->secim();
            $this->satirlar = array_map(fn ($x) => ['id' => $x['hizmet']->id, 'ad' => (string) $x['hizmet']->product?->name,
                'musteri' => (string) $x['hizmet']->user?->name, 'eski' => $x['eski'], 'yeni' => $x['yeni'],
                'durum' => $x['durum'], 'not' => $x['not']], Hostpanel::tasimaOnizle($a, $b));
        } catch (\Throwable $e) {
            $this->hata = $e->getMessage();
        }
    }

    public function tasi(): void
    {
        abort_unless(static::canAccess(), 403);
        $this->uyarilar = [];
        try {
            [$a, $b] = $this->secim();
        } catch (\Throwable $e) {
            $this->hata = $e->getMessage();

            return;
        }
        $n = 0;
        foreach ($this->satirlar ?? [] as $x) {
            if ($x['durum'] !== 'hazir' || !($s = Service::find($x['id']))) {
                continue;
            }
            try {
                array_push($this->uyarilar, ...Hostpanel::tasi($s, $a, $b)); // durumu yeniden denetler
                $n++;
            } catch (\Throwable $e) {
                $this->uyarilar[] = $e->getMessage();
            }
        }
        $not = $n . ' hizmet ' . $b->name . ' sunucusuna bağlandı.';
        if ($n && $this->kapat) {
            $u = Hostpanel::sunucuyuBirak($a, $b);
            $not .= ' ' . $a->name . ' yeni hesaba kapatıldı' . ($u ? ", {$u} ürün yeni sunucuya bağlandı." : '.');
        }
        $bildirim = Notification::make()->title($n ? 'Taşıma tamamlandı' : 'Taşınacak hazır hizmet yok')->body($not);
        ($n && !$this->uyarilar ? $bildirim->success() : $bildirim->warning())->send();
        $this->denetle();
    }
}
