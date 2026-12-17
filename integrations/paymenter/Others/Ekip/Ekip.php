<?php

namespace Paymenter\Extensions\Others\Ekip;

use App\Admin\Pages\Dashboard;
use App\Admin\Resources\TicketResource;
use App\Admin\Resources\TicketResource\Pages\EditTicket;
use App\Attributes\ExtensionMeta;
use App\Classes\Extension\Extension;
use App\Helpers\ExtensionHelper;
use App\Models\Setting;
use App\Models\Ticket;
use App\Models\TicketMessage;
use App\Models\User;
use App\Providers\SettingsProvider;
use Filament\Facades\Filament;
use Filament\Support\Facades\FilamentView;
use Filament\View\PanelsRenderHook;
use Illuminate\Http\UploadedFile;
use Illuminate\Support\Facades\Auth;
use Illuminate\Support\Facades\Blade;
use Illuminate\Support\Facades\Event;
use Illuminate\Support\Facades\Route;
use Illuminate\Support\Facades\Schema;
use Illuminate\Support\Facades\View;
use Illuminate\Support\HtmlString;
use Illuminate\Support\Str;
use Livewire\Livewire;
use Paymenter\Extensions\Others\Ekip\Livewire\AkisOzet;
use Paymenter\Extensions\Others\Ekip\Livewire\Bildirimler;
use Paymenter\Extensions\Others\Ekip\Livewire\OzelNotlar;
use Paymenter\Extensions\Others\Ekip\Models\Ayar;
use Paymenter\Extensions\Others\Ekip\Models\Bildirim;
use Paymenter\Extensions\Others\Ekip\Models\Departman;
use Paymenter\Extensions\Others\Ekip\Models\Ek;
use Paymenter\Extensions\Others\Ekip\Models\Uye;
use Throwable;

/**
 * Ekip çalışma alanı (yönetim paneli içi intranet):
 *  - Departmanlar (alt departmanlar), unvanlar (Departman Yöneticisi, Temsilcisi...) ve şirket yapısı
 *  - Personel arası mesajlaşma: özel sohbetler, sohbet grupları, departman sohbetleri; dosya/resim, yanıt, tepki
 *  - Akış: departmanlara göre hedeflenebilen duyurular, yorumlar, beğeniler
 *  - Departmanlar arası iç talepler: departman değiştirme/ekleme, kişi ekleme, çözüm notu (bilgi birikimi)
 *  - Bildirimler: üst çubukta zil, sesli/sessiz, masaüstü bildirimi, rahatsız etmeyin
 *  - Müşteri destek taleplerinde müşterinin görmediği özel notlar
 */
#[ExtensionMeta(
    name: 'Ekip çalışma alanı',
    description: 'Departmanlar, personel mesajlaşması, akış, departmanlar arası talepler, bildirimler ve destek taleplerinde özel notlar.',
    version: '1.0.0',
    author: 'Hostpanel',
)]
class Ekip extends Extension
{
    public const GRUP = 'Ekip';

    private static array $izin = [];

    private static array $deps = [];

    public function getConfig($values = [])
    {
        return [[
            'name' => 'Notice',
            'type' => 'placeholder',
            'label' => new HtmlString('Yönetim panelinde <strong>Ekip</strong> menüsü: Akış, Mesajlar, İç talepler, Şirket yapısı, Departmanlar ve Unvanlar. '
                . 'Müşteri destek departmanları artık Departmanlar sayfasından yönetilir ("Müşteri destek departmanı" seçeneği).'),
        ]];
    }

    public function installed()
    {
        ExtensionHelper::runMigrations('extensions/Others/Ekip/database/migrations');
    }

    public function enabled($extension = null)
    {
        $this->installed();
    }

    public function uninstalled()
    {
        ExtensionHelper::rollbackMigrations('extensions/Others/Ekip/database/migrations');
    }

    public static function aktif(): bool
    {
        static $v = null;
        try {
            return $v ??= Schema::hasTable('ext_ekip_ayarlar');
        } catch (Throwable) {
            return $v = false;
        }
    }

    public function boot()
    {
        View::addNamespace('ekip', __DIR__ . '/resources/views');
        Livewire::component('ekip.bildirimler', Bildirimler::class);
        Livewire::component('ekip.ozel-notlar', OzelNotlar::class);
        Livewire::component('ekip.akis-ozet', AkisOzet::class);

        Event::listen('permissions', fn () => [
            'admin.ekip.departmanlar' => 'Ekip: departman ve unvanları yönet',
            'admin.ekip.duyuru' => 'Ekip: tüm şirkete duyuru yayınla, gönderileri yönet',
            'admin.ekip.talepler' => 'Ekip: tüm iç talepleri gör ve yönet',
        ]);

        Route::middleware(['web', 'auth'])->get('/admin/ekip/ek/{ek}', function (string $ek) {
            $e = Ek::where('uuid', $ek)->firstOrFail();
            abort_unless($e->erisebilir((int) Auth::id()), 404);
            $yol = \Illuminate\Support\Facades\Storage::disk('local')->path($e->yol);
            abort_unless(is_file($yol), 404);
            $ad = str_replace(['"', "\r", "\n", '\\'], '', $e->ad);
            $inline = !request()->boolean('indir') && ($e->resimMi() || $e->mime === 'application/pdf');

            return response()->file($yol, [
                'Content-Type' => $e->mime,
                'X-Content-Type-Options' => 'nosniff',
                'Cache-Control' => 'private, max-age=3600',
                'Content-Security-Policy' => $e->mime === 'application/pdf' ? "default-src 'none'" : "default-src 'none'; img-src 'self'; style-src 'unsafe-inline'; sandbox",
                'Content-Disposition' => ($inline ? 'inline' : 'attachment') . '; filename="' . addcslashes(Str::ascii($ad), '"') . '"; filename*=UTF-8\'\'' . rawurlencode($ad),
            ]);
        })->name('ekip.ek');
        // bildirime tıklanınca: okundu say ve hedefe git
        Route::middleware(['web', 'auth'])->get('/admin/ekip/bildirim/{id}', function (int $id) {
            $b = Bildirim::where('user_id', Auth::id())->findOrFail($id);
            $b->update(['okundu_at' => $b->okundu_at ?? now()]);
            $url = (string) $b->url;

            return redirect(str_starts_with($url, url('/')) || str_starts_with($url, '/') ? $url : url('/admin'));
        })->whereNumber('id')->name('ekip.bildirim');

        if (!self::aktif()) {
            return;
        }

        // "Ekip" menü grubu en üstte
        // (Panel::navigationGroups() mevcut listeye ekler; sırayı değiştirmek için liste doğrudan yeniden yazılır)
        Filament::serving(function () {
            $p = Filament::getCurrentOrDefaultPanel();
            if ($p && $p->getId() === 'admin') {
                (function () {
                    $eski = array_values(array_filter((array) $this->navigationGroups, fn ($g) => $g !== Ekip::GRUP));
                    $this->navigationGroups = array_merge([Ekip::GRUP], $eski);
                })->call($p);
            }
        });

        FilamentView::registerRenderHook(PanelsRenderHook::HEAD_END, fn () => view('ekip::stil')->render());
        FilamentView::registerRenderHook(PanelsRenderHook::GLOBAL_SEARCH_AFTER,
            fn () => self::personelMi((int) Auth::id()) ? Blade::render('@livewire("ekip.bildirimler")') : '');
        // müşteri talebinde özel notlar (müşteri görmez)
        FilamentView::registerRenderHook(PanelsRenderHook::PAGE_END, function () {
            $c = Livewire::current();
            $t = $c?->record ?? null;

            return $t instanceof Ticket ? Blade::render('@livewire("ekip.ozel-notlar", ["ticketId" => $id], key("ekip-notlar-" . $id))', ['id' => $t->id]) : '';
        }, scopes: EditTicket::class);
        // panelin ana sayfasında son duyurular
        FilamentView::registerRenderHook(PanelsRenderHook::PAGE_HEADER_WIDGETS_BEFORE,
            fn () => Blade::render('@livewire("ekip.akis-ozet")'), scopes: Dashboard::class);

        // müşteri destek talepleri -> ilgili departmanın personeline bildirim
        Ticket::created(function (Ticket $t) {
            if (!$t->department) {
                return;
            }
            $d = Departman::where('ad', $t->department)->first();
            if ($d) {
                self::bildir($d->uyeler()->pluck('user_id')->all(), 'destek', 'Yeni destek talebi: ' . Str::limit($t->subject, 80),
                    $d->ad . ' departmanına yeni bir müşteri talebi geldi.', TicketResource::getUrl('edit', ['record' => $t], panel: 'admin'),
                    haric: (int) Auth::id());
            }
        });
        TicketMessage::created(function (TicketMessage $m) {
            $t = $m->ticket;
            if (!$t || $m->user_id !== $t->user_id) {
                return; // yalnızca müşterinin yanıtları
            }
            $alicilar = $t->assigned_to ? [$t->assigned_to] : (Departman::where('ad', (string) $t->department)->first()?->uyeler()->pluck('user_id')->all() ?? []);
            self::bildir($alicilar, 'destek', 'Müşteri yanıtladı: ' . Str::limit($t->subject, 80), Str::limit(strip_tags((string) $m->message), 140),
                TicketResource::getUrl('edit', ['record' => $t], panel: 'admin'), 'ticket:' . $t->id);
        });
    }

    // ---------------------------------------------------------------- yetki / kişi

    public static function yetkili(string $izin, ?int $uid = null): bool
    {
        $uid ??= (int) Auth::id();
        if (!$uid) {
            return false;
        }

        return self::$izin[$uid . '|' . $izin] ??= (bool) User::with('role')->find($uid)?->hasPermission($izin);
    }

    public static function personelMi(?int $uid): bool
    {
        return $uid && (bool) User::whereKey($uid)->whereNotNull('role_id')->exists();
    }

    /** @return \Illuminate\Database\Eloquent\Collection<User> */
    public static function personel()
    {
        return User::whereNotNull('role_id')->orderBy('first_name')->orderBy('last_name')->get();
    }

    public static function personelSecenekleri(array $haric = []): array
    {
        return self::personel()->reject(fn ($u) => in_array($u->id, $haric))->mapWithKeys(fn ($u) => [$u->id => $u->name])->all();
    }

    /** Kullanıcının üye olduğu departmanlar; $ustler: üst departmanlar da (alt departmana gelen duyuru üst departmanı kapsamaz, tersi kapsar). */
    public static function departmanIdleri(int $uid, bool $ustler = false): array
    {
        $k = $uid . ($ustler ? 'u' : '');
        if (isset(self::$deps[$k])) {
            return self::$deps[$k];
        }
        $ids = Uye::where('user_id', $uid)->pluck('departman_id')->map(fn ($i) => (int) $i)->all();
        if ($ustler && $ids) {
            $ust = Departman::pluck('ust_id', 'id')->all();
            foreach ($ids as $id) {
                $i = 0;
                while (($id = $ust[$id] ?? null) && $i++ < 10) {
                    $ids[] = (int) $id;
                }
            }
            $ids = array_values(array_unique($ids));
        }

        return self::$deps[$k] = $ids;
    }

    /** Kullanıcının yönetici unvanıyla bulunduğu departmanlar. */
    public static function yonettigiDepartmanlar(int $uid): array
    {
        return Uye::where('user_id', $uid)->whereHas('unvan', fn ($q) => $q->where('yonetici', true))
            ->pluck('departman_id')->map(fn ($i) => (int) $i)->all();
    }

    public static function cevrimici(?Ayar $a): bool
    {
        return $a?->son_gorulme && $a->son_gorulme->gt(now()->subSeconds(75));
    }

    // ---------------------------------------------------------------- bildirim

    /**
     * Bildirim gönderir. $anahtar verilirse aynı konudaki okunmamış bildirim yenisi açılmadan güncellenir
     * (ör. aynı sohbetten gelen 5 mesaj tek satırda "5 yeni mesaj").
     */
    public static function bildir(array $uids, string $tur, string $baslik, ?string $metin = null, ?string $url = null, ?string $anahtar = null, ?int $haric = null): void
    {
        $haric ??= (int) Auth::id();
        foreach (array_unique(array_map('intval', $uids)) as $uid) {
            if (!$uid || $uid === $haric) {
                continue;
            }
            $var = $anahtar ? Bildirim::where('user_id', $uid)->where('anahtar', $anahtar)->whereNull('okundu_at')->first() : null;
            if ($var) {
                $var->update(['baslik' => $baslik, 'metin' => Str::limit((string) $metin, 480), 'url' => $url, 'sayi' => $var->sayi + 1]);
            } else {
                Bildirim::create(['user_id' => $uid, 'tur' => $tur, 'anahtar' => $anahtar, 'baslik' => Str::limit($baslik, 250),
                    'metin' => $metin !== null ? Str::limit($metin, 480) : null, 'url' => $url]);
            }
        }
    }

    // ---------------------------------------------------------------- dosya

    public const MAKS_MB = 10;

    /** Dosya uygunsa null, değilse hata metni. Destek eklerindeki güvenlik denetimi (Yönetim eklentisi) kullanılır. */
    public static function denetle(UploadedFile $f): ?string
    {
        if (class_exists(\Paymenter\Extensions\Others\Yonetim\Destek::class)) {
            return \Paymenter\Extensions\Others\Yonetim\Destek::denetle($f);
        }
        $ext = strtolower($f->getClientOriginalExtension());
        if (!in_array($ext, ['jpg', 'jpeg', 'png', 'gif', 'webp', 'pdf', 'txt', 'csv', 'docx', 'xlsx'], true)) {
            return '“' . $f->getClientOriginalName() . '”: bu dosya türüne izin verilmiyor.';
        }

        return $f->getSize() > self::MAKS_MB * 1048576 ? '“' . $f->getClientOriginalName() . '”: dosya 10 MB\'tan büyük olamaz.' : null;
    }

    public static function kabulMetni(): string
    {
        return class_exists(\Paymenter\Extensions\Others\Yonetim\Destek::class)
            ? \Paymenter\Extensions\Others\Yonetim\Destek::kabulMetni()
            : 'Resim, PDF, TXT, CSV, DOCX, XLSX';
    }

    /** Yüklenen dosyaları kaydeder; uygunsuz olanların hata metinlerini döner. */
    public static function dosyalariKaydet(array $dosyalar, string $sahipTur, int $sahipId, ?int $uid = null): array
    {
        $hatalar = [];
        foreach ($dosyalar as $f) {
            if (!$f instanceof UploadedFile) {
                continue;
            }
            if ($h = self::denetle($f)) {
                $hatalar[] = $h;

                continue;
            }
            $uuid = (string) Str::uuid();
            $ext = strtolower($f->getClientOriginalExtension());
            $yol = $f->storeAs('ekip/' . now()->format('Y/m'), $uuid . ($ext ? '.' . $ext : ''), 'local');
            Ek::create([
                'uuid' => $uuid, 'sahip_tur' => $sahipTur, 'sahip_id' => $sahipId, 'user_id' => $uid ?? (int) Auth::id(),
                'yol' => $yol, 'ad' => Str::limit($f->getClientOriginalName(), 200, ''),
                'mime' => (string) ((new \finfo(FILEINFO_MIME_TYPE))->file($f->getRealPath()) ?: $f->getMimeType()), 'boyut' => (int) $f->getSize(),
            ]);
        }

        return $hatalar;
    }

    // ---------------------------------------------------------------- metin

    /** Kullanıcı metni: HTML kaçışlı, bağlantılar tıklanır, satır sonları korunur, **kalın** desteklenir. */
    public static function metin(?string $s): HtmlString
    {
        $h = e((string) $s);
        $h = preg_replace('~(https?://[^\s<]+[^\s<.,;:!?)\]\'"])~u', '<a href="$1" target="_blank" rel="noopener noreferrer nofollow">$1</a>', $h);
        $h = preg_replace('~\*\*(.+?)\*\*~u', '<strong>$1</strong>', $h);

        return new HtmlString(nl2br($h, false));
    }

    /** Remix simgesi (yönetim paneli simgeleri SVG olarak çizer; simge yazı tipi yüklü değildir). */
    public static function ikon(string $ad, string $sinif = '', string $stil = ''): HtmlString
    {
        try {
            return new HtmlString(svg($ad, trim('ek-i ' . $sinif), $stil !== '' ? ['style' => $stil] : [])->toHtml());
        } catch (Throwable) {
            return new HtmlString('');
        }
    }

    public static function basHarfler(?User $u): string
    {
        if (!$u) {
            return '?';
        }

        return mb_strtoupper(mb_substr((string) $u->first_name, 0, 1) . mb_substr((string) $u->last_name, 0, 1)) ?: '?';
    }

    /** Kişiye sabit bir renk tonu (0-359). */
    public static function ton(?int $id): int
    {
        return (($id ?? 0) * 137) % 360;
    }

    // ---------------------------------------------------------------- müşteri destek departmanları

    /**
     * "Müşteri destek departmanı" işaretli departmanlar Paymenter'ın talep departmanları ayarına yazılır;
     * böylece müşteri talep açarken bu departmanları seçer.
     */
    public static function destekDepartmanlariniEsitle(): void
    {
        $adlar = Departman::where('musteri_destegi', true)->orderBy('sira')->orderBy('ad')->pluck('ad')->unique()->values()->all();
        if (!$adlar) {
            return; // ayar boş bırakılamaz
        }
        $simdi = (array) config('settings.ticket_departments', []);
        if ($simdi === $adlar) {
            return;
        }
        Setting::updateOrCreate(['key' => 'ticket_departments', 'settingable_type' => null, 'settingable_id' => null],
            ['value' => json_encode($adlar, JSON_UNESCAPED_UNICODE), 'type' => 'array']);
        try {
            SettingsProvider::flushCache();
        } catch (Throwable) {
        }
    }
}
