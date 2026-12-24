<?php

namespace Paymenter\Extensions\Others\Yonetim\Admin\Pages;

use Filament\Actions\Action;
use Filament\Forms\Components\TextInput;
use Filament\Forms\Components\Toggle;
use Filament\Forms\Concerns\InteractsWithForms;
use Filament\Forms\Contracts\HasForms;
use Filament\Notifications\Notification;
use Filament\Pages\Page;
use Filament\Schemas\Components\Actions;
use Filament\Schemas\Components\Form;
use Filament\Schemas\Components\Section;
use Filament\Schemas\Schema;
use Illuminate\Support\Facades\Auth;
use Paymenter\Extensions\Others\Yonetim\Demo;

/** Demo modu: siteyi tanıtım amaçlı gösterir; yeni üyelik ve siparişi kapatır (Demo.php). */
class DemoModu extends Page implements HasForms
{
    use InteractsWithForms;

    protected string $view = 'yonetim::demo-modu';

    protected static ?string $slug = 'demo-modu';

    protected static ?string $title = 'Demo modu';

    protected static ?string $navigationLabel = 'Demo modu';

    protected static string|\BackedEnum|null $navigationIcon = 'ri-presentation-line';

    protected static string|\UnitEnum|null $navigationGroup = 'Configuration';

    protected static ?int $navigationSort = 8;

    public ?array $data = [];

    public static function canAccess(): bool
    {
        return (bool) Auth::user()?->hasPermission('admin.settings.view');
    }

    private static function yazabilir(): bool
    {
        return (bool) Auth::user()?->hasPermission('admin.settings.update');
    }

    public function mount(): void
    {
        $this->form->fill(['aktif' => Demo::aktif(), 'github' => Demo::github(), 'rehber' => Demo::rehber()]);
    }

    public function form(Schema $schema): Schema
    {
        $yaz = self::yazabilir();

        return $schema->components([
            Form::make([
                Section::make('Ayarlar')->schema([
                    Toggle::make('aktif')->label('Siteyi demo olarak göster')->disabled(!$yaz)
                        ->helperText('Yeni üyelik ve yeni sipariş kapanır, her vitrin sayfasında demo şeridi görünür, site arama motorlarına kapanır. '
                            . 'Mevcut müşterilerin girişi, faturaları ve hizmetleri etkilenmez. Kapatınca site eski haline döner.'),
                    TextInput::make('github')->label('GitHub adresi')->url()->startsWith(['https://'])->maxLength(255)->disabled(!$yaz),
                    TextInput::make('rehber')->label('Kurulum rehberi adresi')->url()->startsWith(['https://'])->maxLength(255)->disabled(!$yaz)
                        ->helperText('Boş bırakılırsa rehber düğmesi gösterilmez.'),
                ]),
            ])->livewireSubmitHandler('kaydet')
                ->footer([Actions::make([Action::make('kaydet')->label('Kaydet')->submit('kaydet')->visible($yaz)])]),
        ])->statePath('data');
    }

    public function kaydet(): void
    {
        abort_unless(self::yazabilir(), 403);
        $d = $this->form->getState();
        Demo::ayarla((bool) $d['aktif'], (string) ($d['github'] ?? ''), (string) ($d['rehber'] ?? ''));
        Notification::make()->title($d['aktif'] ? 'Demo modu açık' : 'Demo modu kapalı')->success()->send();
    }
}
