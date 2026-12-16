<?php

namespace Paymenter\Extensions\Servers\Hostpanel\Livewire;

use App\Helpers\ExtensionHelper;
use App\Models\Product;
use App\Models\Service;
use Filament\Notifications\Notification;
use Illuminate\Support\Facades\Auth;
use Illuminate\Support\Facades\DB;
use Livewire\Attributes\Locked;
use Livewire\Component;
use Paymenter\Extensions\Servers\Hostpanel\Hostpanel;

/**
 * Yönetim > Hizmetler > Düzenle: "Paketi değiştir". Hizmeti başka bir Hostpanel paketine (yükseltme/düşürme)
 * veri kaybı olmadan geçirir. Kullanım hedef pakete sığmıyorsa ne kadar yer açılması gerektiği gösterilir ve geçiş yapılmaz.
 * Hostpanel değişikliği reddederse Paymenter'daki kayıt da geri alınır.
 */
class PaketDegistir extends Component
{
    #[Locked]
    public int $serviceId;

    public ?int $hedef = null;

    public bool $fiyat = true;

    /** Paket değişikliğiyle birlikte silinecek siteler ("Web sitesini sil ve paketi değiştir") */
    public array $silinecek = [];

    public ?string $hata = null;

    public static function yetkili(): bool
    {
        return (bool) Auth::user()?->hasPermission('admin.services.update');
    }

    public function mount(int $serviceId): void
    {
        abort_unless(self::yetkili(), 403);
        $this->serviceId = $serviceId;
    }

    private function hizmet(): Service
    {
        return Service::with(['product.server', 'plan', 'properties', 'configs'])->findOrFail($this->serviceId);
    }

    public function adaylar()
    {
        $s = $this->hizmet();

        return Product::where('server_id', $s->product->server_id)->where('id', '!=', $s->product_id)->with('plans')->orderBy('name')->get();
    }

    private function plan(Service $s, Product $p)
    {
        return $p->plans->first(fn ($pl) => $pl->billing_period == $s->plan?->billing_period && $pl->billing_unit == $s->plan?->billing_unit && $pl->type == $s->plan?->type)
            ?? $p->plans->first();
    }

    public function updatedHedef(): void
    {
        $this->hata = null;
        $this->silinecek = [];
        // web paketinden yalnızca e-posta paketine geçişte tüm siteler silinmeli: hepsi baştan işaretli gelir
        $p = $this->hedef ? $this->adaylar()->firstWhere('id', $this->hedef) : null;
        $k = $p ? Hostpanel::paketKontrol($this->hizmet(), $p) : null;
        if ($k && $k['site_sil'] > 0 && $k['site_sil'] >= count($k['siteler'])) {
            $this->silinecek = $k['siteler'];
        }
    }

    /** Seçilen siteler hesabın gerçek siteleriyle sınırlanır. */
    private function silinecekler(Service $s): array
    {
        return array_values(array_intersect(array_map('strval', $this->silinecek), Hostpanel::siteler($s)));
    }

    public function uygula(): void
    {
        abort_unless(self::yetkili(), 403);
        $this->hata = null;
        $s = $this->hizmet();
        $p = $this->hedef ? Product::with(['plans', 'server', 'settings'])->where('server_id', $s->product->server_id)->find($this->hedef) : null;
        if (!$p || $p->id === $s->product_id) {
            $this->hata = 'Geçilecek paketi seçin.';

            return;
        }
        $sil = $this->silinecekler($s);
        $k = Hostpanel::paketKontrol($s, $p, [], $sil);
        if (!$k['uygun']) {
            $this->hata = implode(' ', $k['sorunlar']);

            return;
        }
        $plan = $this->plan($s, $p);
        if (!$plan) {
            $this->hata = 'Seçilen paketin fiyat planı yok.';

            return;
        }
        $eski = $s->product->name;
        try {
            DB::transaction(function () use ($s, $p, $plan, $sil) {
                // yönetici değişikliği müşterinin bekleyen düşürme talebinin yerine geçer (fiyat/fatura önce eski hale döner)
                if (Hostpanel::talepIptal($s)) {
                    $s->refresh();
                }
                // siteler Hostpanel'de, yeni paketin sığdığı denetlendikten sonra paketle birlikte silinir
                Hostpanel::silinecekKaydet($s, $p, $sil);
                $s->product_id = $p->id;
                $s->plan_id = $plan->id;
                $s->save();
                $s->refresh();
                if ($this->fiyat) {
                    $s->price = $s->calculatePrice();
                    $s->save();
                    // bekleyen yenileme faturası varsa kalemi yeni fiyata çekilir
                    $f = $s->invoices()->where('status', 'pending')->first();
                    $f?->items()->where('reference_type', Service::class)->where('reference_id', $s->id)->update(['price' => $s->price]);
                }
                if ($s->status === Service::STATUS_ACTIVE || $s->status === Service::STATUS_SUSPENDED) {
                    // Hostpanel reddederse (ör. kota) istisna fırlar ve Paymenter kaydı geri alınır
                    ExtensionHelper::upgradeServer($s);
                }
            });
        } catch (\Throwable $e) {
            report($e);
            $this->hata = 'Paket değiştirilemedi, hiçbir şey değişmedi: ' . $e->getMessage();

            return;
        }
        Notification::make()->title('Paket değiştirildi')->body("{$eski} → {$p->name}. "
            . ($sil ? 'Silinen site: ' . implode(', ', $sil) . ' (dosyalar ve veritabanı dökümleri arşivlendi). Diğer veriler korundu.' : 'Veriler korundu.'))->success()->send();
        $this->redirect(\App\Admin\Resources\ServiceResource::getUrl('edit', ['record' => $s->id]));
    }

    public function render()
    {
        $s = $this->hizmet();
        $adaylar = $this->adaylar();
        $secili = $this->hedef ? $adaylar->firstWhere('id', $this->hedef) : null;

        return view('hostpanel::paket-degistir', [
            'hizmet' => $s,
            'adaylar' => $adaylar,
            'kontrol' => $secili ? Hostpanel::paketKontrol($s, $secili) : null,
            'talep' => Hostpanel::planliTalep($s),
            // tüm aday siteler silinse pakete sığıyor mu (sığmıyorsa "sil ve değiştir" sunulmaz)
            'silSonra' => $secili ? Hostpanel::paketKontrol($s, $secili, [], Hostpanel::siteler($s)) : null,
            'secimle' => $secili && $this->silinecek ? Hostpanel::paketKontrol($s, $secili, [], $this->silinecekler($s)) : null,
            'secili' => $secili,
            'planVar' => $secili ? (bool) $this->plan($s, $secili) : true,
        ]);
    }
}
