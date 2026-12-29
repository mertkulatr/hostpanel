<?php

namespace Paymenter\Extensions\Others\Ekip\Admin\Pages;

use Filament\Notifications\Notification;
use Filament\Pages\Page;
use Illuminate\Support\Facades\Auth;
use Illuminate\Support\Facades\DB;
use Illuminate\Support\Str;
use Livewire\Attributes\Url;
use Livewire\WithFileUploads;
use Paymenter\Extensions\Others\Ekip\Ekip;
use Paymenter\Extensions\Others\Ekip\Models\Ayar;
use Paymenter\Extensions\Others\Ekip\Models\Bildirim;
use Paymenter\Extensions\Others\Ekip\Models\Mesaj;
use Paymenter\Extensions\Others\Ekip\Models\Sohbet;
use Paymenter\Extensions\Others\Ekip\Models\SohbetUye;
use Paymenter\Extensions\Others\Ekip\Models\Tepki;

/** Personel arası mesajlaşma: özel sohbetler, sohbet grupları ve departman sohbetleri. */
class Mesajlar extends Page
{
    use WithFileUploads;

    protected string $view = 'ekip::mesajlar';

    protected static ?string $slug = 'ekip/mesajlar';

    protected static ?string $title = 'Mesajlar';

    protected static ?string $navigationLabel = 'Mesajlar';

    protected static string|\BackedEnum|null $navigationIcon = 'ri-chat-3-line';

    protected static string|\BackedEnum|null $activeNavigationIcon = 'ri-chat-3-fill';

    protected static string|\UnitEnum|null $navigationGroup = Ekip::GRUP;

    protected static ?int $navigationSort = 2;

    #[Url(as: 'sohbet')]
    public ?int $sohbetId = null;

    public string $ara = '';

    public string $metin = '';

    public array $dosyalar = [];

    public array $yeniDosyalar = [];

    public ?int $yanitId = null;

    public ?int $duzenleId = null;

    public int $limit = 60;

    public ?int $grupId = null; // düzenlenen grup (null: yeni)

    public array $grup = ['ad' => '', 'aciklama' => '', 'uyeler' => []];

    public string $kisiAra = '';

    public static function canAccess(): bool
    {
        return Ekip::personelMi((int) Auth::id());
    }

    public static function getNavigationBadge(): ?string
    {
        $n = array_sum(self::okunmamis((int) Auth::id()));

        return $n ? (string) $n : null;
    }

    public static function getNavigationBadgeColor(): ?string
    {
        return 'danger';
    }

    public function getHeading(): string
    {
        return '';
    }

    public function getMaxContentWidth(): \Filament\Support\Enums\Width|string|null
    {
        return \Filament\Support\Enums\Width::Full;
    }

    /** sohbet_id => okunmamış mesaj sayısı */
    public static function okunmamis(int $uid): array
    {
        if (!$uid) {
            return [];
        }

        return DB::table('ext_ekip_sohbet_uyeleri as su')
            ->join('ext_ekip_mesajlar as m', function ($j) use ($uid) {
                $j->on('m.sohbet_id', '=', 'su.sohbet_id')->whereColumn('m.id', '>', 'su.son_okunan_id')
                    ->where(fn ($w) => $w->whereNull('m.user_id')->orWhere('m.user_id', '!=', $uid));
            })
            ->where('su.user_id', $uid)->groupBy('su.sohbet_id')
            ->selectRaw('su.sohbet_id, count(m.id) as n')->pluck('n', 'sohbet_id')
            ->map(fn ($n) => (int) $n)->all();
    }

    public function mount(): void
    {
        $uid = (int) Auth::id();
        if ($kisi = (int) request()->query('kisi')) {
            if ($kisi !== $uid && Ekip::personelMi($kisi)) {
                $this->sohbetId = Sohbet::ozel($uid, $kisi)->id;
            }
        }
        if ($this->sohbetId && !$this->uyelik()) {
            $this->sohbetId = null;
        }
        $this->okundu();
    }

    private function uid(): int
    {
        return (int) Auth::id();
    }

    private function uyelik(?int $sohbetId = null): ?SohbetUye
    {
        $id = $sohbetId ?? $this->sohbetId;

        return $id ? SohbetUye::where('sohbet_id', $id)->where('user_id', $this->uid())->first() : null;
    }

    private function sohbet(): ?Sohbet
    {
        return $this->sohbetId && $this->uyelik() ? Sohbet::find($this->sohbetId) : null;
    }

    public function sec(int $id): void
    {
        if (!$this->uyelik($id)) {
            return;
        }
        $this->sohbetId = $id;
        $this->limit = 60;
        $this->reset(['metin', 'dosyalar', 'yanitId', 'duzenleId']);
        $this->resetErrorBag();
        $this->okundu();
        $this->dispatch('ekip-asagi');
    }

    public function kapat(): void
    {
        $this->sohbetId = null;
    }

    /** Açık sohbeti okundu say; çevrimiçi bilgisini güncelle. Sayfa birkaç saniyede bir çağırır. */
    public function okundu(): void
    {
        if ($this->sohbetId && !$this->uyelik()) {
            $this->sohbetId = null; // gruptan çıkarıldı ya da sohbet silindi
        }
        $a = Ayar::icin($this->uid());
        $a->forceFill(['son_gorulme' => now(), 'aktif_sohbet_id' => $this->sohbetId])->save();
        if (!$this->sohbetId) {
            return;
        }
        $son = (int) Mesaj::where('sohbet_id', $this->sohbetId)->max('id');
        SohbetUye::where('sohbet_id', $this->sohbetId)->where('user_id', $this->uid())
            ->where('son_okunan_id', '<', $son)->update(['son_okunan_id' => $son]);
        Bildirim::where('user_id', $this->uid())->where('anahtar', 'sohbet:' . $this->sohbetId)->whereNull('okundu_at')
            ->update(['okundu_at' => now()]);
    }

    public function yokla(): void
    {
        $this->okundu();
    }

    public function daha(): void
    {
        $this->limit += 60;
    }

    // ------------------------------------------------------------ dosyalar

    public function updatedYeniDosyalar(): void
    {
        $this->resetErrorBag('dosyalar');
        foreach ($this->yeniDosyalar as $f) {
            if ($h = Ekip::denetle($f)) {
                $this->addError('dosyalar', $h);
            } elseif (count($this->dosyalar) < 10) {
                $this->dosyalar[] = $f;
            } else {
                $this->addError('dosyalar', 'Bir mesaja en fazla 10 dosya eklenebilir.');
            }
        }
        $this->yeniDosyalar = [];
    }

    public function dosyaKaldir(int $i): void
    {
        unset($this->dosyalar[$i]);
        $this->dosyalar = array_values($this->dosyalar);
    }

    // ------------------------------------------------------------ mesaj

    public function gonder(): void
    {
        $s = $this->sohbet();
        if (!$s) {
            return;
        }
        $metin = trim($this->metin);
        if (mb_strlen($metin) > 5000) {
            $this->addError('metin', 'Mesaj en fazla 5000 karakter olabilir.');

            return;
        }

        if ($this->duzenleId) {
            $m = Mesaj::where('sohbet_id', $s->id)->where('user_id', $this->uid())->whereNull('silindi_at')->find($this->duzenleId);
            if ($m && $metin !== '') {
                $m->update(['metin' => $metin, 'duzenlendi_at' => now()]);
            }
            $this->reset(['metin', 'duzenleId']);

            return;
        }
        if ($metin === '' && !$this->dosyalar) {
            return;
        }
        $yanit = $this->yanitId ? Mesaj::where('sohbet_id', $s->id)->find($this->yanitId) : null;
        $m = $s->mesajlar()->create(['user_id' => $this->uid(), 'metin' => $metin !== '' ? $metin : null, 'yanit_id' => $yanit?->id]);
        $hatalar = Ekip::dosyalariKaydet($this->dosyalar, 'mesaj', $m->id);
        if ($metin === '' && !$m->ekler()->exists()) {
            $m->delete();
        } else {
            $s->update(['son_mesaj_at' => now()]);
            $this->bildir($s, $m);
        }
        foreach ($hatalar as $h) {
            $this->addError('dosyalar', $h);
        }
        $this->reset(['metin', 'dosyalar', 'yanitId']);
        $this->okundu();
        $this->dispatch('ekip-asagi');
    }

    private function bildir(Sohbet $s, Mesaj $m): void
    {
        $ben = Auth::user();
        $onizleme = $m->metin ? Str::limit($m->metin, 140) : '📎 Dosya gönderdi';
        $alicilar = SohbetUye::where('sohbet_id', $s->id)->where('user_id', '!=', $ben->id)->where('sessiz', false)->pluck('user_id')->all();
        // sohbeti o anda açık olanlara bildirim gerekmez
        $bakan = Ayar::whereIn('user_id', $alicilar)->where('aktif_sohbet_id', $s->id)->where('son_gorulme', '>', now()->subSeconds(15))->pluck('user_id')->all();
        $baslik = $s->tur === 'grup' ? $s->ad . ' · ' . $ben->name : $ben->name;
        Ekip::bildir(array_diff($alicilar, $bakan), 'mesaj', $baslik, $onizleme, static::getUrl(['sohbet' => $s->id]), 'sohbet:' . $s->id);
    }

    public function yanitla(int $id): void
    {
        $this->duzenleId = null;
        $this->yanitId = Mesaj::where('sohbet_id', $this->sohbetId)->whereNull('silindi_at')->find($id)?->id;
        $this->dispatch('ekip-odak');
    }

    public function duzenle(int $id): void
    {
        $m = Mesaj::where('sohbet_id', $this->sohbetId)->where('user_id', $this->uid())->whereNull('silindi_at')->find($id);
        if ($m) {
            $this->yanitId = null;
            $this->duzenleId = $m->id;
            $this->metin = (string) $m->metin;
            $this->dispatch('ekip-odak');
        }
    }

    public function vazgec(): void
    {
        $this->reset(['yanitId', 'duzenleId']);
        $this->metin = '';
    }

    public function sil(int $id): void
    {
        $m = Mesaj::where('sohbet_id', $this->sohbetId)->where('user_id', $this->uid())->find($id);
        if ($m) {
            $m->ekler()->get()->each->delete();
            Tepki::where('hedef_tur', 'mesaj')->where('hedef_id', $m->id)->delete();
            $m->update(['metin' => null, 'silindi_at' => now()]);
        }
    }

    public function tepki(int $id, string $emoji): void
    {
        $m = Mesaj::where('sohbet_id', $this->sohbetId)->whereNull('silindi_at')->find($id);
        if ($m && $this->uyelik()) {
            Tepki::degistir('mesaj', $m->id, $this->uid(), $emoji);
        }
    }

    // ------------------------------------------------------------ sohbet / grup

    public function ozelBaslat(int $kisi): void
    {
        if ($kisi === $this->uid() || !Ekip::personelMi($kisi)) {
            return;
        }
        $this->dispatch('close-modal', id: 'ekip-yeni');
        $this->sec(Sohbet::ozel($this->uid(), $kisi)->id);
    }

    public function sessiz(): void
    {
        $u = $this->uyelik();
        $u?->update(['sessiz' => !$u->sessiz]);
    }

    public function grupAc(bool $duzenle = false): void
    {
        $this->resetErrorBag();
        $this->kisiAra = '';
        $s = $duzenle ? $this->sohbet() : null;
        if ($s && $s->tur === 'grup' && !$s->departman_id && $s->yoneticiMi($this->uid())) {
            $this->grupId = $s->id;
            $this->grup = ['ad' => (string) $s->ad, 'aciklama' => (string) $s->aciklama,
                'uyeler' => $s->uyeler()->where('user_id', '!=', $this->uid())->pluck('user_id')->map(fn ($i) => (string) $i)->all()];
        } else {
            $this->grupId = null;
            $this->grup = ['ad' => '', 'aciklama' => '', 'uyeler' => []];
        }
        $this->dispatch('open-modal', id: 'ekip-grup');
    }

    public function grupKaydet(): void
    {
        $this->validate([
            'grup.ad' => 'required|string|max:80',
            'grup.aciklama' => 'nullable|string|max:300',
            'grup.uyeler' => 'array|min:1',
        ], [], ['grup.ad' => 'Grup adı', 'grup.uyeler' => 'Üyeler']);
        $ben = Auth::user();
        $istenen = collect($this->grup['uyeler'])->map(fn ($i) => (int) $i)
            ->filter(fn ($i) => $i !== $ben->id && Ekip::personelMi($i))->unique()->values();

        if ($this->grupId) {
            $s = Sohbet::where('tur', 'grup')->whereNull('departman_id')->find($this->grupId);
            if (!$s || !$s->yoneticiMi($ben->id)) {
                return;
            }
            $s->update(['ad' => $this->grup['ad'], 'aciklama' => $this->grup['aciklama'] ?: null]);
            $mevcut = $s->uyeler()->where('user_id', '!=', $ben->id)->pluck('user_id')->map(fn ($i) => (int) $i);
            $eklenen = $istenen->diff($mevcut);
            $cikan = $mevcut->diff($istenen);
            $son = (int) $s->mesajlar()->max('id');
            foreach ($eklenen as $u) {
                SohbetUye::firstOrCreate(['sohbet_id' => $s->id, 'user_id' => $u], ['son_okunan_id' => $son]);
            }
            SohbetUye::where('sohbet_id', $s->id)->whereIn('user_id', $cikan)->delete();
            $ad = fn ($ids) => \App\Models\User::whereIn('id', $ids)->get()->map->name->implode(', ');
            if ($eklenen->isNotEmpty()) {
                $s->sistemMesaji($ben->name . ' gruba ekledi: ' . $ad($eklenen));
                Ekip::bildir($eklenen->all(), 'mesaj', 'Gruba eklendiniz: ' . $s->ad, $ben->name . ' sizi gruba ekledi.', static::getUrl(['sohbet' => $s->id]));
            }
            if ($cikan->isNotEmpty()) {
                $s->sistemMesaji($ben->name . ' gruptan çıkardı: ' . $ad($cikan));
            }
        } else {
            $s = Sohbet::create(['tur' => 'grup', 'ad' => $this->grup['ad'], 'aciklama' => $this->grup['aciklama'] ?: null, 'olusturan_id' => $ben->id]);
            SohbetUye::create(['sohbet_id' => $s->id, 'user_id' => $ben->id, 'yonetici' => true]);
            foreach ($istenen as $u) {
                SohbetUye::create(['sohbet_id' => $s->id, 'user_id' => $u]);
            }
            $s->sistemMesaji($ben->name . ' grubu oluşturdu.');
            Ekip::bildir($istenen->all(), 'mesaj', 'Gruba eklendiniz: ' . $s->ad, $ben->name . ' sizi yeni bir sohbet grubuna ekledi.', static::getUrl(['sohbet' => $s->id]));
        }
        $this->dispatch('close-modal', id: 'ekip-grup');
        Notification::make()->title($this->grupId ? 'Grup güncellendi' : 'Grup oluşturuldu')->success()->send();
        $this->sec($s->id);
    }

    public function yoneticiDegistir(int $kisi): void
    {
        $s = $this->sohbet();
        if (!$s || $s->tur !== 'grup' || $s->departman_id || !$s->yoneticiMi($this->uid()) || $kisi === $this->uid()) {
            return;
        }
        $u = SohbetUye::where('sohbet_id', $s->id)->where('user_id', $kisi)->first();
        $u?->update(['yonetici' => !$u->yonetici]);
    }

    public function ayril(): void
    {
        $s = $this->sohbet();
        if (!$s || $s->tur !== 'grup' || $s->departman_id) {
            return;
        }
        SohbetUye::where('sohbet_id', $s->id)->where('user_id', $this->uid())->delete();
        $s->sistemMesaji(Auth::user()->name . ' gruptan ayrıldı.');
        // yöneticisiz kalan gruba en eski üye yönetici olur
        if (!$s->uyeler()->where('yonetici', true)->exists()) {
            $s->uyeler()->orderBy('id')->first()?->update(['yonetici' => true]);
        }
        $this->sohbetId = null;
        Notification::make()->title('Gruptan ayrıldınız')->success()->send();
    }

    public function grupSil(): void
    {
        $s = $this->sohbet();
        if (!$s || $s->tur !== 'grup' || $s->departman_id || !$s->yoneticiMi($this->uid())) {
            return;
        }
        $ids = $s->mesajlar()->pluck('id');
        \Paymenter\Extensions\Others\Ekip\Models\Ek::where('sahip_tur', 'mesaj')->whereIn('sahip_id', $ids)->get()->each->delete();
        Tepki::where('hedef_tur', 'mesaj')->whereIn('hedef_id', $ids)->delete();
        $s->delete();
        $this->sohbetId = null;
        $this->dispatch('close-modal', id: 'ekip-grup');
        Notification::make()->title('Grup silindi')->success()->send();
    }

    // ------------------------------------------------------------ görünüm

    protected function getViewData(): array
    {
        $uid = $this->uid();
        $okunmamis = self::okunmamis($uid);
        $uyelikler = SohbetUye::where('user_id', $uid)->pluck('sohbet_id');
        $sohbetler = Sohbet::whereIn('id', $uyelikler)->with('kullanicilar')
            ->orderByRaw('COALESCE(son_mesaj_at, created_at) DESC')->get();
        $sonlar = Mesaj::whereIn('id', Mesaj::selectRaw('max(id)')->whereIn('sohbet_id', $sohbetler->pluck('id'))->groupBy('sohbet_id'))
            ->with('user')->get()->keyBy('sohbet_id');
        $ayarlar = Ayar::whereIn('user_id', $sohbetler->flatMap->kullanicilar->pluck('id')->unique())->get()->keyBy('user_id');

        $ara = mb_strtolower(trim($this->ara));
        $liste = $sohbetler->map(fn (Sohbet $s) => [
            'id' => $s->id,
            'tur' => $s->tur,
            'departman' => (bool) $s->departman_id,
            'ad' => $s->adFor($uid),
            'karsi' => $s->karsiFor($uid),
            'cevrimici' => ($k = $s->karsiFor($uid)) ? Ekip::cevrimici($ayarlar[$k->id] ?? null) : false,
            'son' => $sonlar[$s->id] ?? null,
            'okunmamis' => $okunmamis[$s->id] ?? 0,
        ])->filter(fn ($s) => $ara === '' || str_contains(mb_strtolower($s['ad']), $ara))->values();

        $s = $this->sohbet();
        $mesajlar = collect();
        $dahaVar = false;
        $uyeler = collect();
        $benimUyelik = null;
        if ($s) {
            $q = $s->mesajlar()->with(['user', 'ekler', 'tepkiler.user', 'yanit.user', 'yanit.ekler'])->orderByDesc('id');
            $mesajlar = $q->limit($this->limit + 1)->get();
            $dahaVar = $mesajlar->count() > $this->limit;
            $mesajlar = $mesajlar->take($this->limit)->reverse()->values();
            $uyeler = $s->uyeler()->with('user')->get()->sortBy(fn ($u) => [!$u->yonetici, $u->user?->name])->values();
            $benimUyelik = $uyeler->firstWhere('user_id', $uid);
            $ayarlar = $ayarlar->union(Ayar::whereIn('user_id', $uyeler->pluck('user_id'))->get()->keyBy('user_id'));
        }

        $kisiAra = mb_strtolower(trim($this->kisiAra));

        return [
            'uid' => $uid,
            'liste' => $liste,
            'sohbet' => $s,
            'mesajlar' => $mesajlar,
            'dahaVar' => $dahaVar,
            'uyeler' => $uyeler,
            'benimUyelik' => $benimUyelik,
            'yonetici' => $s?->yoneticiMi($uid) ?? false,
            'ayarlar' => $ayarlar,
            'personel' => Ekip::personel()->reject(fn ($u) => $u->id === $uid)
                ->filter(fn ($u) => $kisiAra === '' || str_contains(mb_strtolower($u->name . ' ' . $u->email), $kisiAra))->values(),
            'yanit' => $s && $this->yanitId ? Mesaj::with('user')->where('sohbet_id', $s->id)->find($this->yanitId) : null,
            'emojiler' => Tepki::EMOJILER,
        ];
    }
}
