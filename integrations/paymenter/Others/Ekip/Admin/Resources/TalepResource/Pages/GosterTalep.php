<?php

namespace Paymenter\Extensions\Others\Ekip\Admin\Resources\TalepResource\Pages;

use App\Admin\Resources\TicketResource;
use App\Models\Ticket;
use App\Models\User;
use Filament\Actions\Action;
use Filament\Actions\ActionGroup;
use Filament\Actions\DeleteAction;
use Filament\Forms\Components\CheckboxList;
use Filament\Forms\Components\Select;
use Filament\Forms\Components\Textarea;
use Filament\Forms\Components\TextInput;
use Filament\Notifications\Notification;
use Filament\Resources\Pages\Concerns\InteractsWithRecord;
use Filament\Resources\Pages\Page;
use Filament\Schemas\Components\Utilities\Get;
use Illuminate\Support\Facades\Auth;
use Illuminate\Support\Str;
use Livewire\WithFileUploads;
use Paymenter\Extensions\Others\Ekip\Admin\Resources\TalepResource;
use Paymenter\Extensions\Others\Ekip\Ekip;
use Paymenter\Extensions\Others\Ekip\Models\Bildirim;
use Paymenter\Extensions\Others\Ekip\Models\Departman;
use Paymenter\Extensions\Others\Ekip\Models\Talep;
use Paymenter\Extensions\Others\Ekip\Models\Uye;

/**
 * İç talep sayfası: yazışma + departmanları değiştirme/ekleme, kişi ekleme, durum/öncelik, çözüm notu.
 * Talebi görebilen herkes düzenleyebilir; her değişiklik talebin geçmişine yazılır.
 */
class GosterTalep extends Page
{
    use InteractsWithRecord;
    use WithFileUploads;

    protected static string $resource = TalepResource::class;

    protected string $view = 'ekip::talep';

    public string $metin = '';

    public array $dosyalar = [];

    public array $yeniDosyalar = [];

    public function mount(int|string $record): void
    {
        $this->record = $this->resolveRecord($record);
        abort_unless($this->record->gorebilir((int) Auth::id()), 403);
        $this->okundu();
    }

    private function talep(): Talep
    {
        return $this->record;
    }

    public function getTitle(): string
    {
        return '#' . $this->record->id . ' ' . $this->record->konu;
    }

    public function getBreadcrumbs(): array
    {
        return [TalepResource::getUrl() => 'İç talepler', '#' . $this->record->id];
    }

    private function okundu(): void
    {
        Bildirim::where('user_id', Auth::id())->where('anahtar', 'talep:' . $this->record->id)->whereNull('okundu_at')->update(['okundu_at' => now()]);
    }

    public function yokla(): void
    {
        $this->record->refresh();
        $this->okundu();
    }

    private function url(): string
    {
        return TalepResource::getUrl('view', ['record' => $this->record]);
    }

    private function bildir(string $baslik, ?string $metin = null, array $ekAlicilar = []): void
    {
        Ekip::bildir(array_merge($this->talep()->ilgiliIdler(), $ekAlicilar), 'talep', $baslik . ': ' . Str::limit($this->record->konu, 80),
            $metin, $this->url(), 'talep:' . $this->record->id);
    }

    // ------------------------------------------------------------ yazışma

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
    }

    public function dosyaKaldir(int $i): void
    {
        unset($this->dosyalar[$i]);
        $this->dosyalar = array_values($this->dosyalar);
    }

    public function gonder(): void
    {
        $metin = trim($this->metin);
        if ($metin === '' && !$this->dosyalar) {
            $this->addError('metin', 'Mesaj yazın ya da dosya ekleyin.');

            return;
        }
        if (mb_strlen($metin) > 10000) {
            $this->addError('metin', 'Mesaj en fazla 10000 karakter olabilir.');

            return;
        }
        $t = $this->talep();
        $m = $t->mesajlar()->create(['user_id' => Auth::id(), 'tur' => 'mesaj', 'metin' => $metin ?: null]);
        $hatalar = Ekip::dosyalariKaydet($this->dosyalar, 'talep_mesaj', $m->id);
        if ($metin === '' && !$m->ekler()->exists()) {
            $m->delete();
        } else {
            // yanıt gelen açık talep "işlemde" sayılır (açanın kendi mesajı hariç)
            if ($t->durum === 'acik' && $t->olusturan_id !== (int) Auth::id()) {
                $t->update(['durum' => 'islemde']);
                $t->sistemNotu('Durum: Açık → İşlemde (yanıtlandı)', (int) Auth::id());
            }
            $t->touch();
            $this->bildir(Auth::user()->name . ' yazdı', $metin !== '' ? Str::limit($metin, 160) : '📎 Dosya ekledi');
        }
        $this->reset(['metin', 'dosyalar']);
        foreach ($hatalar as $h) {
            $this->addError('dosyalar', $h);
        }
        $this->record->refresh();
    }

    // ------------------------------------------------------------ eylemler

    protected function getHeaderActions(): array
    {
        $ben = fn () => Auth::user()->name;

        return [
            Action::make('durum')->label('Durum')->icon('ri-flag-line')->color('gray')
                ->fillForm(fn () => ['durum' => $this->record->durum, 'cozum' => $this->record->cozum])
                ->schema([
                    Select::make('durum')->label('Durum')->options(Talep::DURUMLAR)->required()->live(),
                    Textarea::make('cozum')->label('Çözüm / bilgi notu')->rows(5)->maxLength(5000)
                        ->visible(fn (Get $get) => $get('durum') === 'cozuldu')
                        ->helperText('Sorunun nasıl çözüldüğünü kısaca yazın. Not "Bilgi bankası" sekmesinde diğer departmanlar için aranabilir kalır.'),
                ])
                ->action(function (array $data) use ($ben) {
                    $t = $this->talep();
                    $eski = $t->durum;
                    $t->update([
                        'durum' => $data['durum'],
                        'cozum' => $data['durum'] === 'cozuldu' ? (trim((string) ($data['cozum'] ?? '')) ?: $t->cozum) : $t->cozum,
                        'cozuldu_at' => $data['durum'] === 'cozuldu' ? ($t->cozuldu_at ?? now()) : null,
                    ]);
                    if ($eski !== $data['durum']) {
                        $t->sistemNotu($ben() . ' durumu değiştirdi: ' . Talep::DURUMLAR[$eski] . ' → ' . Talep::DURUMLAR[$data['durum']], (int) Auth::id());
                        $this->bildir('Durum: ' . Talep::DURUMLAR[$data['durum']], $ben() . ' talebin durumunu değiştirdi.');
                    }
                    Notification::make()->title('Durum güncellendi')->success()->send();
                }),
            Action::make('departmanlar')->label('Departmanlar')->icon('ri-building-2-line')->color('gray')
                ->modalHeading('Departmanları değiştir / ekle')
                ->modalDescription('Yanlış departmana açıldıysa işaretini kaldırıp doğrusunu seçin; başka bir departmanın da dahil olması gerekiyorsa onu da işaretleyin.')
                ->fillForm(fn () => ['departmanlar' => $this->record->departmanlar()->pluck('ext_ekip_departmanlar.id')->map(fn ($i) => (string) $i)->all()])
                ->schema([
                    CheckboxList::make('departmanlar')->label('Departmanlar')->required()->columns(2)
                        ->options(fn () => TalepResource::departmanSecenekleri() + $this->record->departmanlar->mapWithKeys(fn ($d) => [$d->id => $d->tam_ad])->all()),
                ])
                ->action(function (array $data) use ($ben) {
                    $t = $this->talep();
                    $once = $t->departmanlar()->pluck('ext_ekip_departmanlar.id')->map(fn ($i) => (int) $i)->all();
                    $sonra = array_map('intval', $data['departmanlar']);
                    $eklenen = array_diff($sonra, $once);
                    $cikan = array_diff($once, $sonra);
                    if (!$eklenen && !$cikan) {
                        return;
                    }
                    $t->departmanlar()->sync($sonra);
                    $ad = fn ($ids) => Departman::whereIn('id', $ids)->pluck('ad')->implode(', ');
                    $not = $ben() . ($eklenen && $cikan && count($once) === 1 && count($sonra) === 1
                        ? ' departmanı değiştirdi: ' . $ad($cikan) . ' → ' . $ad($eklenen)
                        : trim(($eklenen ? ' departman ekledi: ' . $ad($eklenen) : '') . ($eklenen && $cikan ? ';' : '') . ($cikan ? ' departman çıkardı: ' . $ad($cikan) : '')));
                    $t->sistemNotu($not, (int) Auth::id());
                    if ($eklenen) {
                        Ekip::bildir(Uye::whereIn('departman_id', $eklenen)->pluck('user_id')->all(), 'talep',
                            'Departmanınıza iç talep yönlendirildi: ' . Str::limit($t->konu, 80), $not, $this->url(), 'talep:' . $t->id);
                    }
                    $this->record->refresh();
                    Notification::make()->title('Departmanlar güncellendi')->success()->send();
                }),
            Action::make('kisiler')->label('Kişiler')->icon('ri-user-add-line')->color('gray')
                ->modalHeading('Talebe kişi ekle / çıkar')
                ->modalDescription('Departman üyeleri talebi zaten görür. Buraya departman dışından dahil etmek istediğiniz kişileri ekleyin.')
                ->fillForm(fn () => ['kisiler' => $this->record->kisiler()->pluck('users.id')->map(fn ($i) => (string) $i)->all()])
                ->schema([
                    Select::make('kisiler')->label('Kişiler')->multiple()->searchable()->options(fn () => Ekip::personelSecenekleri()),
                ])
                ->action(function (array $data) use ($ben) {
                    $t = $this->talep();
                    $gecerli = array_keys(Ekip::personelSecenekleri());
                    $sonra = array_values(array_intersect(array_map('intval', $data['kisiler'] ?? []), $gecerli));
                    $once = $t->kisiler()->pluck('users.id')->map(fn ($i) => (int) $i)->all();
                    $eklenen = array_diff($sonra, $once);
                    $cikan = array_diff($once, $sonra);
                    $t->kisiler()->sync($sonra);
                    $ad = fn ($ids) => User::whereIn('id', $ids)->get()->map->name->implode(', ');
                    if ($eklenen) {
                        $t->sistemNotu($ben() . ' kişi ekledi: ' . $ad($eklenen), (int) Auth::id());
                        Ekip::bildir($eklenen, 'talep', 'Bir iç talebe eklendiniz: ' . Str::limit($t->konu, 80), $ben() . ' sizi talebe ekledi.', $this->url(), 'talep:' . $t->id);
                    }
                    if ($cikan) {
                        $t->sistemNotu($ben() . ' kişi çıkardı: ' . $ad($cikan), (int) Auth::id());
                    }
                    $this->record->refresh();
                    Notification::make()->title('Kişiler güncellendi')->success()->send();
                }),
            ActionGroup::make([
                Action::make('duzenle')->label('Konu ve önceliği düzenle')->icon('ri-edit-line')
                    ->fillForm(fn () => ['konu' => $this->record->konu, 'oncelik' => $this->record->oncelik, 'ticket_id' => $this->record->ticket_id])
                    ->schema([
                        TextInput::make('konu')->label('Konu')->required()->maxLength(200),
                        Select::make('oncelik')->label('Öncelik')->options(Talep::ONCELIKLER)->required(),
                        Select::make('ticket_id')->label('İlgili müşteri talebi')->searchable()->placeholder('Yok')
                            ->getSearchResultsUsing(fn (string $search) => Ticket::query()
                                ->where(fn ($w) => $w->where('subject', 'like', "%{$search}%")->orWhere('id', (int) ltrim($search, '#')))
                                ->orderByDesc('id')->limit(20)->get()->mapWithKeys(fn ($t) => [$t->id => "#{$t->id} {$t->subject}"]))
                            ->getOptionLabelUsing(fn ($value) => ($t = Ticket::find($value)) ? "#{$t->id} {$t->subject}" : null),
                    ])
                    ->action(function (array $data) use ($ben) {
                        $t = $this->talep();
                        $notlar = [];
                        if ($t->konu !== $data['konu']) {
                            $notlar[] = 'konuyu değiştirdi';
                        }
                        if ($t->oncelik !== $data['oncelik']) {
                            $notlar[] = 'önceliği değiştirdi: ' . Talep::ONCELIKLER[$t->oncelik] . ' → ' . Talep::ONCELIKLER[$data['oncelik']];
                        }
                        if ((int) $t->ticket_id !== (int) ($data['ticket_id'] ?? 0)) {
                            $notlar[] = $data['ticket_id'] ? 'müşteri talebi #' . $data['ticket_id'] . ' ile ilişkilendirdi' : 'müşteri talebi bağlantısını kaldırdı';
                        }
                        $t->update(['konu' => $data['konu'], 'oncelik' => $data['oncelik'], 'ticket_id' => $data['ticket_id'] ?: null]);
                        if ($notlar) {
                            $t->sistemNotu($ben() . ' ' . implode('; ', $notlar), (int) Auth::id());
                        }
                        Notification::make()->title('Talep güncellendi')->success()->send();
                    }),
                DeleteAction::make()->label('Talebi sil')
                    ->visible(fn () => TalepResource::canDelete($this->record))
                    ->modalDescription('Talep, tüm mesajları ve ekleriyle silinir.')
                    ->before(function () {
                        $ids = $this->record->mesajlar()->pluck('id');
                        \Paymenter\Extensions\Others\Ekip\Models\Ek::where('sahip_tur', 'talep_mesaj')->whereIn('sahip_id', $ids)->get()->each->delete();
                    })
                    ->successRedirectUrl(TalepResource::getUrl()),
            ])->icon('ri-more-2-fill')->color('gray')->button()->label('Diğer'),
        ];
    }

    protected function getViewData(): array
    {
        $t = $this->talep();
        $t->load(['mesajlar.user.role', 'mesajlar.ekler', 'departmanlar.uyeler.user', 'kisiler', 'olusturan', 'ticket']);

        return [
            't' => $t,
            'uid' => (int) Auth::id(),
            'ticketUrl' => $t->ticket ? TicketResource::getUrl('edit', ['record' => $t->ticket]) : null,
        ];
    }
}
