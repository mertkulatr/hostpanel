<?php

namespace Paymenter\Extensions\Others\Ekip\Admin\Pages;

use Filament\Notifications\Notification;
use Filament\Pages\Page;
use Illuminate\Support\Facades\Auth;
use Illuminate\Support\Str;
use Livewire\WithFileUploads;
use Paymenter\Extensions\Others\Ekip\Ekip;
use Paymenter\Extensions\Others\Ekip\Models\Ayar;
use Paymenter\Extensions\Others\Ekip\Models\Departman;
use Paymenter\Extensions\Others\Ekip\Models\Gonderi;
use Paymenter\Extensions\Others\Ekip\Models\Tepki;
use Paymenter\Extensions\Others\Ekip\Models\Uye;
use Paymenter\Extensions\Others\Ekip\Models\Yorum;

/**
 * Akış: şirket içi duyurular ve bilgilendirmeler. Gönderi herkese ya da seçilen departmanlara (alt departmanlarıyla) gösterilir.
 *  - "Ekip: tüm şirkete duyuru" yetkisi: herkese / her departmana yazar, önemli işaretler, sabitler
 *  - Departman yöneticisi: yönettiği departmanlara yazar, önemli işaretler
 *  - Diğer personel: üyesi olduğu departmanlara yazar
 */
class Akis extends Page
{
    use WithFileUploads;

    protected string $view = 'ekip::akis';

    protected static ?string $slug = 'ekip/akis';

    protected static ?string $title = 'Akış';

    protected static ?string $navigationLabel = 'Akış';

    protected static string|\BackedEnum|null $navigationIcon = 'ri-megaphone-line';

    protected static string|\BackedEnum|null $activeNavigationIcon = 'ri-megaphone-fill';

    protected static string|\UnitEnum|null $navigationGroup = Ekip::GRUP;

    protected static ?int $navigationSort = 1;

    public array $yeni = ['baslik' => '', 'metin' => '', 'hedef' => [], 'onemli' => false, 'sabit' => false];

    public array $dosyalar = [];

    public array $yeniDosyalar = [];

    public bool $yaziyor = false;

    public ?int $filtreDep = null;

    public bool $sadeceOnemli = false;

    public int $limit = 15;

    public array $yorum = [];

    public array $acik = [];

    public ?int $duzenleId = null;

    public array $duzen = ['baslik' => '', 'metin' => ''];

    public static function canAccess(): bool
    {
        return Ekip::personelMi((int) Auth::id());
    }

    public static function getNavigationBadge(): ?string
    {
        $uid = (int) Auth::id();
        if (!$uid) {
            return null;
        }
        $gor = Ayar::where('user_id', $uid)->value('akis_goruldu_at');
        $n = Gonderi::gorunur($uid)->where('user_id', '!=', $uid)->when($gor, fn ($q) => $q->where('created_at', '>', $gor))->count();

        return $n ? (string) min($n, 99) : null;
    }

    public function getSubheading(): ?string
    {
        return 'Şirket içi duyurular ve bilgilendirmeler. Gönderiler herkese ya da seçtiğiniz departmanlara gösterilir.';
    }

    public function mount(): void
    {
        Ayar::icin((int) Auth::id())->forceFill(['akis_goruldu_at' => now()])->save();
        \Paymenter\Extensions\Others\Ekip\Models\Bildirim::where('user_id', Auth::id())->whereIn('tur', ['gonderi', 'yorum'])
            ->whereNull('okundu_at')->update(['okundu_at' => now()]);
    }

    private function uid(): int
    {
        return (int) Auth::id();
    }

    /** Kullanıcının gönderi yazabileceği departmanlar (id => ad). Herkese yazabiliyorsa tümü. */
    public function hedefSecenekleri(): array
    {
        $uid = $this->uid();
        if (Ekip::yetkili('admin.ekip.duyuru')) {
            return Departman::secenekler();
        }
        $ids = Ekip::departmanIdleri($uid);
        // yönetici, yönettiği departmanın alt departmanlarına da yazabilir
        $yon = Ekip::yonettigiDepartmanlar($uid);
        if ($yon) {
            $hepsi = Departman::pluck('ust_id', 'id')->all();
            foreach ($hepsi as $id => $ust) {
                $i = 0;
                $u = $ust;
                while ($u && $i++ < 10) {
                    if (in_array((int) $u, $yon, true)) {
                        $ids[] = (int) $id;

                        break;
                    }
                    $u = $hepsi[$u] ?? null;
                }
            }
        }

        return Departman::secenekler(fn ($q) => $q->whereIn('id', array_unique($ids) ?: [0]));
    }

    public function herkeseYazabilir(): bool
    {
        return Ekip::yetkili('admin.ekip.duyuru');
    }

    public function onemliIsaretleyebilir(): bool
    {
        return $this->herkeseYazabilir() || Ekip::yonettigiDepartmanlar($this->uid()) !== [];
    }

    // ---------------------------------------------------------- dosya

    public function updatedYeniDosyalar(): void
    {
        $this->resetErrorBag('dosyalar');
        foreach ($this->yeniDosyalar as $f) {
            if ($h = Ekip::denetle($f)) {
                $this->addError('dosyalar', $h);
            } elseif (count($this->dosyalar) < 10) {
                $this->dosyalar[] = $f;
            }
        }
        $this->yeniDosyalar = [];
        $this->yaziyor = true;
    }

    public function dosyaKaldir(int $i): void
    {
        unset($this->dosyalar[$i]);
        $this->dosyalar = array_values($this->dosyalar);
    }

    // ---------------------------------------------------------- gönderi

    public function paylas(): void
    {
        $this->validate([
            'yeni.baslik' => 'nullable|string|max:150',
            'yeni.metin' => 'nullable|string|max:10000',
            'yeni.hedef' => 'array',
        ], [], ['yeni.baslik' => 'Başlık', 'yeni.metin' => 'Metin']);
        $metin = trim((string) $this->yeni['metin']);
        if ($metin === '' && !$this->dosyalar) {
            $this->addError('yeni.metin', 'Bir şeyler yazın ya da dosya ekleyin.');

            return;
        }
        $izinli = array_map('intval', array_keys($this->hedefSecenekleri()));
        $hedef = array_values(array_intersect(array_map('intval', $this->yeni['hedef']), $izinli));
        if (!$hedef && !$this->herkeseYazabilir()) {
            $this->addError('yeni.hedef', $izinli ? 'Gönderinin gösterileceği departmanı seçin.' : 'Bir departmana üye olmadığınız için gönderi paylaşamazsınız.');

            return;
        }
        $g = Gonderi::create([
            'user_id' => $this->uid(),
            'baslik' => trim((string) $this->yeni['baslik']) ?: null,
            'metin' => $metin ?: null,
            'onemli' => $this->onemliIsaretleyebilir() && $this->yeni['onemli'],
            'sabit' => $this->herkeseYazabilir() && $this->yeni['sabit'],
        ]);
        $g->departmanlar()->sync($hedef);
        $hatalar = Ekip::dosyalariKaydet($this->dosyalar, 'gonderi', $g->id);

        // hedef kitleye bildirim (alt departman üyeleri dahil)
        if ($hedef) {
            $hepsi = Departman::pluck('ust_id', 'id')->all();
            $kapsam = [];
            foreach (array_keys($hepsi) as $id) {
                $i = 0;
                $u = $id;
                while ($u && $i++ < 10) {
                    if (in_array((int) $u, $hedef, true)) {
                        $kapsam[] = (int) $id;

                        break;
                    }
                    $u = $hepsi[$u] ?? null;
                }
            }
            $alicilar = Uye::whereIn('departman_id', $kapsam)->pluck('user_id')->all();
        } else {
            $alicilar = Ekip::personel()->pluck('id')->all();
        }
        Ekip::bildir($alicilar, 'gonderi', ($g->onemli ? '❗ ' : '') . Auth::user()->name . ': ' . ($g->baslik ?: 'yeni gönderi'),
            Str::limit((string) $g->metin, 160), static::getUrl() . '#g-' . $g->id);

        $this->reset(['yeni', 'dosyalar', 'yaziyor']);
        foreach ($hatalar as $h) {
            $this->addError('dosyalar', $h);
        }
        Notification::make()->title('Gönderi paylaşıldı')->success()->send();
    }

    public function duzenleAc(int $id): void
    {
        $g = Gonderi::find($id);
        if ($g && $g->duzenleyebilir($this->uid())) {
            $this->duzenleId = $g->id;
            $this->duzen = ['baslik' => (string) $g->baslik, 'metin' => (string) $g->metin];
        }
    }

    public function duzenleKaydet(): void
    {
        $g = Gonderi::find($this->duzenleId);
        if ($g && $g->duzenleyebilir($this->uid())) {
            $this->validate(['duzen.baslik' => 'nullable|string|max:150', 'duzen.metin' => 'nullable|string|max:10000']);
            $g->update(['baslik' => trim($this->duzen['baslik']) ?: null, 'metin' => trim($this->duzen['metin']) ?: null]);
        }
        $this->duzenleId = null;
    }

    public function sil(int $id): void
    {
        $g = Gonderi::find($id);
        if ($g && $g->duzenleyebilir($this->uid())) {
            $g->ekler()->get()->each->delete();
            Tepki::where('hedef_tur', 'gonderi')->where('hedef_id', $g->id)->delete();
            Tepki::where('hedef_tur', 'yorum')->whereIn('hedef_id', $g->yorumlar()->pluck('id'))->delete();
            $g->delete();
            Notification::make()->title('Gönderi silindi')->success()->send();
        }
    }

    public function sabitle(int $id): void
    {
        $g = Gonderi::find($id);
        if ($g && $this->herkeseYazabilir()) {
            $g->update(['sabit' => !$g->sabit]);
        }
    }

    public function begen(int $id, string $emoji = '👍'): void
    {
        $g = Gonderi::find($id);
        if ($g && $g->gorebilir($this->uid())) {
            Tepki::degistir('gonderi', $g->id, $this->uid(), $emoji);
        }
    }

    public function yorumBegen(int $id): void
    {
        $y = Yorum::find($id);
        if ($y && $y->gonderi?->gorebilir($this->uid())) {
            Tepki::degistir('yorum', $y->id, $this->uid(), '👍');
        }
    }

    public function yorumYap(int $id): void
    {
        $metin = trim((string) ($this->yorum[$id] ?? ''));
        $g = Gonderi::find($id);
        if ($metin === '' || !$g || !$g->gorebilir($this->uid())) {
            return;
        }
        $g->yorumlar()->create(['user_id' => $this->uid(), 'metin' => Str::limit($metin, 3000, '')]);
        $this->yorum[$id] = '';
        $this->acik[$id] = true;
        $ilgili = array_merge([$g->user_id], $g->yorumlar()->pluck('user_id')->all());
        Ekip::bildir($ilgili, 'yorum', Auth::user()->name . ' yorum yaptı: ' . ($g->baslik ?: Str::limit((string) $g->metin, 50)),
            Str::limit($metin, 160), static::getUrl() . '#g-' . $g->id, 'gonderi:' . $g->id);
    }

    public function yorumSil(int $id): void
    {
        $y = Yorum::find($id);
        if ($y && ($y->user_id === $this->uid() || Ekip::yetkili('admin.ekip.duyuru'))) {
            Tepki::where('hedef_tur', 'yorum')->where('hedef_id', $y->id)->delete();
            $y->delete();
        }
    }

    public function daha(): void
    {
        $this->limit += 15;
    }

    protected function getViewData(): array
    {
        $uid = $this->uid();
        $q = Gonderi::gorunur($uid)->with(['user.role', 'departmanlar', 'ekler', 'tepkiler.user', 'yorumlar.user', 'yorumlar.tepkiler.user'])
            ->when($this->filtreDep, fn ($q) => $q->whereHas('departmanlar', fn ($d) => $d->where('ext_ekip_departmanlar.id', $this->filtreDep)))
            ->when($this->sadeceOnemli, fn ($q) => $q->where('onemli', true))
            ->orderByDesc('sabit')->orderByDesc('id');
        $gonderiler = $q->limit($this->limit + 1)->get();
        $ayarlar = Ayar::where('son_gorulme', '>', now()->subSeconds(75))->pluck('user_id');

        return [
            'uid' => $uid,
            'gonderiler' => $gonderiler->take($this->limit),
            'dahaVar' => $gonderiler->count() > $this->limit,
            'hedefler' => $this->hedefSecenekleri(),
            'herkese' => $this->herkeseYazabilir(),
            'onemliYetki' => $this->onemliIsaretleyebilir(),
            'yonetici' => Ekip::yetkili('admin.ekip.duyuru'),
            'departmanlar' => Departman::secenekler(fn ($q) => $q->whereIn('id', Ekip::yetkili('admin.ekip.duyuru') ? Departman::pluck('id') : Ekip::departmanIdleri($uid, true))),
            'benimDepler' => Departman::whereIn('id', Ekip::departmanIdleri($uid))->get(),
            'cevrimici' => \App\Models\User::whereIn('id', $ayarlar)->whereNotNull('role_id')->orderBy('first_name')->get(),
        ];
    }
}
