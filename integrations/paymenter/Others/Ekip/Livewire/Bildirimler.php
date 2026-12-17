<?php

namespace Paymenter\Extensions\Others\Ekip\Livewire;

use Filament\Notifications\Notification;
use Illuminate\Support\Facades\Auth;
use Livewire\Component;
use Paymenter\Extensions\Others\Ekip\Ekip;
use Paymenter\Extensions\Others\Ekip\Models\Ayar;
use Paymenter\Extensions\Others\Ekip\Models\Bildirim;

/**
 * Üst çubuktaki bildirim zili: 15 sn'de bir yeni bildirimleri denetler; ayara göre sesli uyarı,
 * masaüstü bildirimi ve ekranda kısa uyarı gösterir. "Rahatsız etmeyin" açıkken yalnızca sayaç artar.
 */
class Bildirimler extends Component
{
    public string $son = '';

    public bool $ses = true;

    public bool $masaustu = false;

    public bool $rahatsizEtme = false;

    public function mount(): void
    {
        $this->son = now()->toDateTimeString();
        $a = Ayar::icin((int) Auth::id());
        $this->ses = $a->ses;
        $this->masaustu = $a->masaustu;
        $this->rahatsizEtme = $a->rahatsiz_etme;
    }

    private function uid(): int
    {
        return (int) Auth::id();
    }

    public function updated($ad): void
    {
        if (in_array($ad, ['ses', 'masaustu', 'rahatsizEtme'], true)) {
            Ayar::icin($this->uid())->update(['ses' => $this->ses, 'masaustu' => $this->masaustu, 'rahatsiz_etme' => $this->rahatsizEtme]);
        }
    }

    public function yokla(): void
    {
        $uid = $this->uid();
        Ayar::where('user_id', $uid)->update(['son_gorulme' => now()]);
        $yeni = Bildirim::where('user_id', $uid)->whereNull('okundu_at')->where('updated_at', '>', $this->son)->orderBy('updated_at')->get();
        if ($yeni->isEmpty()) {
            return;
        }
        $this->son = $yeni->max('updated_at')->toDateTimeString();
        if ($this->rahatsizEtme) {
            return;
        }
        $b = $yeni->last();
        $this->dispatch('ekip-bildirim', ses: $this->ses, masaustu: $this->masaustu,
            baslik: $b->baslik, metin: (string) $b->metin, url: $b->url ? route('ekip.bildirim', $b->id) : null, adet: $yeni->count());
        Notification::make()->title($b->baslik)->body($yeni->count() > 1 ? $b->metin . "\n(+" . ($yeni->count() - 1) . ' bildirim daha)' : $b->metin)
            ->icon(Bildirim::IKONLAR[$b->tur] ?? 'ri-notification-3-line')->iconColor('primary')->duration(6000)
            ->actions($b->url ? [\Filament\Actions\Action::make('ac')->label('Aç')->url(route('ekip.bildirim', $b->id))->button()->size('sm')] : [])
            ->send();
    }

    public function oku(int $id): void
    {
        $b = Bildirim::where('user_id', $this->uid())->find($id);
        if ($b) {
            $b->update(['okundu_at' => $b->okundu_at ?? now()]);
            if ($b->url) {
                $this->redirect($b->url, navigate: str_contains($b->url, '/admin'));
            }
        }
    }

    public function tumunuOku(): void
    {
        Bildirim::where('user_id', $this->uid())->whereNull('okundu_at')->update(['okundu_at' => now()]);
    }

    public function temizle(): void
    {
        Bildirim::where('user_id', $this->uid())->whereNotNull('okundu_at')->delete();
    }

    public function render()
    {
        $uid = $this->uid();

        return view('ekip::bildirimler', [
            'sayi' => Bildirim::where('user_id', $uid)->whereNull('okundu_at')->count(),
            'liste' => Bildirim::where('user_id', $uid)->orderByRaw('okundu_at IS NULL DESC')->orderByDesc('updated_at')->limit(30)->get(),
        ]);
    }
}
