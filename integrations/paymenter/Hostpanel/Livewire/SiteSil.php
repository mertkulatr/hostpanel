<?php

namespace Paymenter\Extensions\Servers\Hostpanel\Livewire;

use App\Helpers\ExtensionHelper;
use App\Models\Service;
use Illuminate\Support\Facades\Auth;
use Illuminate\Support\Facades\Log;
use Livewire\Attributes\Locked;
use Livewire\Component;
use Paymenter\Extensions\Servers\Hostpanel\Hostpanel;

/**
 * "Web sitesini sil" düğmesi: paket değiştirmede (yalnızca e-posta paketine düşürme, daha az site hakkı)
 * hedef pakete sığmayan siteyi onayla kaldırır. Yönetimde (admin.services.update) ve müşterinin kendi
 * paket değiştirme ekranında kullanılır. Onay için alan adı aynen yazılmalıdır. Hostpanel dosyaları ve
 * veritabanı dökümlerini yönetici için arşivler.
 */
class SiteSil extends Component
{
    #[Locked]
    public int $serviceId;

    #[Locked]
    public string $domain;

    #[Locked]
    public bool $yonetim = false;

    public string $onay = '';

    public ?string $hata = null;

    public function mount(int $serviceId, string $domain, bool $yonetim = false): void
    {
        $this->serviceId = $serviceId;
        $this->domain = $domain;
        $this->yonetim = $yonetim;
        abort_unless($this->yetkili($this->hizmet()), 403);
    }

    private function hizmet(): Service
    {
        return Service::with(['product.server', 'properties', 'configs'])->findOrFail($this->serviceId);
    }

    private function yetkili(Service $s): bool
    {
        $u = Auth::user();
        if (!$u) {
            return false;
        }
        if ($this->yonetim) {
            return (bool) $u->hasPermission('admin.services.update');
        }

        return $s->user_id === $u->id && $s->status === Service::STATUS_ACTIVE;
    }

    public function sil(): void
    {
        $this->hata = null;
        $s = $this->hizmet();
        abort_unless($this->yetkili($s), 403);
        if ($s->product?->server?->extension !== 'Hostpanel') {
            abort(404);
        }
        if (mb_strtolower(trim($this->onay)) !== mb_strtolower($this->domain)) {
            $this->hata = 'Onaylamak için alan adını aynen yazın: ' . $this->domain;

            return;
        }
        if (!in_array($this->domain, Hostpanel::siteler($s), true)) {
            $this->hata = 'Bu site hesabınızda bulunamadı; sayfayı yenileyin.';

            return;
        }
        try {
            ExtensionHelper::callService($s, 'siteSil', [$this->domain], true);
        } catch (\Throwable $e) {
            report($e);
            $this->hata = 'Site silinemedi: ' . $e->getMessage();

            return;
        }
        Log::info('Hostpanel: site silindi', ['service' => $s->id, 'domain' => $this->domain,
            'by' => Auth::id(), 'yonetim' => $this->yonetim]);
        // kullanım yeniden okunsun diye sayfa yenilenir (paket kontrolü güncel veriyle yapılır)
        $this->js('window.location.reload()');
    }

    public function render()
    {
        return view('hostpanel::site-sil');
    }
}
