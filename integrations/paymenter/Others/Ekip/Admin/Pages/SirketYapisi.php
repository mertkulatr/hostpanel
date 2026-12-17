<?php

namespace Paymenter\Extensions\Others\Ekip\Admin\Pages;

use Filament\Actions\Action;
use Filament\Pages\Page;
use Illuminate\Support\Facades\Auth;
use Paymenter\Extensions\Others\Ekip\Admin\Resources\DepartmanResource;
use Paymenter\Extensions\Others\Ekip\Ekip;
use Paymenter\Extensions\Others\Ekip\Models\Ayar;
use Paymenter\Extensions\Others\Ekip\Models\Departman;
use Paymenter\Extensions\Others\Ekip\Models\Uye;

/** Şirket yapısı: departmanlar (alt departmanlarıyla), unvanlarına göre üyeler; herkes görür. */
class SirketYapisi extends Page
{
    protected string $view = 'ekip::sirket-yapisi';

    protected static ?string $slug = 'ekip/sirket-yapisi';

    protected static ?string $title = 'Şirket yapısı';

    protected static ?string $navigationLabel = 'Şirket yapısı';

    protected static string|\BackedEnum|null $navigationIcon = 'ri-organization-chart';

    protected static string|\UnitEnum|null $navigationGroup = Ekip::GRUP;

    protected static ?int $navigationSort = 4;

    public string $ara = '';

    public static function canAccess(): bool
    {
        return Ekip::personelMi((int) Auth::id());
    }

    public function getSubheading(): ?string
    {
        return 'Departmanlar, yöneticileri ve çalışanları. Bir kişiye tıklayarak mesaj gönderebilirsiniz.';
    }

    protected function getHeaderActions(): array
    {
        return [
            Action::make('yonet')->label('Departmanları yönet')->icon('ri-settings-3-line')->color('gray')
                ->url(DepartmanResource::getUrl())->visible(fn () => DepartmanResource::canViewAny()),
        ];
    }

    protected function getViewData(): array
    {
        $ara = mb_strtolower(trim($this->ara));
        $hepsi = Departman::with(['uyeler.user.role', 'uyeler.unvan'])->orderBy('sira')->orderBy('ad')->get();
        $cocuk = $hepsi->groupBy(fn ($d) => (int) $d->ust_id);
        $uyeli = Uye::pluck('user_id')->unique();
        $online = Ayar::where('son_gorulme', '>', now()->subSeconds(75))->pluck('user_id')->map(fn ($i) => (int) $i)->all();
        $eslesir = fn ($u) => $ara === '' || str_contains(mb_strtolower(($u?->name ?? '') . ' ' . ($u?->email ?? '')), $ara);

        return [
            'kokler' => $cocuk[0] ?? collect(),
            'cocuk' => $cocuk,
            'online' => $online,
            'uid' => (int) Auth::id(),
            'eslesir' => $eslesir,
            'departmansiz' => Ekip::personel()->reject(fn ($u) => $uyeli->contains($u->id))->filter($eslesir)->values(),
        ];
    }
}
