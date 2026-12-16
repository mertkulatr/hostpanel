<?php

namespace Paymenter\Extensions\Others\Yasal\Admin\Resources\MetinResource\Pages;

use Filament\Actions\Action;
use Filament\Actions\CreateAction;
use Filament\Forms\Components\Textarea;
use Filament\Forms\Components\TextInput;
use Filament\Notifications\Notification;
use Filament\Resources\Pages\ListRecords;
use Illuminate\Contracts\Support\Htmlable;
use Illuminate\Support\HtmlString;
use Paymenter\Extensions\Others\Yasal\Admin\Resources\MetinResource;
use Paymenter\Extensions\Others\Yasal\Yasal;

class ListMetinler extends ListRecords
{
    protected static string $resource = MetinResource::class;

    public function getSubheading(): string|Htmlable|null
    {
        $eksik = Yasal::eksikler();

        return new HtmlString('Sözleşmeler, KVKK metinleri ve politikalar. Herkese açık sayfa: <a target="_blank" style="color:rgb(var(--primary-600))" href="' . url('/yasal') . '">' . url('/yasal') . '</a>'
            . ($eksik ? '<br><span style="color:rgb(var(--danger-600));font-weight:600">Eksik firma bilgileri: ' . e(implode(', ', $eksik)) . '. Metinlerde [köşeli parantez] olarak görünür; "Firma bilgileri" düğmesinden doldurun.</span>' : ''));
    }

    protected function getHeaderActions(): array
    {
        $yaz = MetinResource::canCreate();

        return [
            Action::make('firma')->label('Firma bilgileri')->icon('ri-building-line')->color('gray')->visible($yaz)
                ->modalHeading('Metinlerde kullanılan firma bilgileri')
                ->modalDescription('Bu bilgiler tüm yasal metinlerdeki yer tutucuların yerine yazılır (ör. {firma_unvan}). Boş bırakılan e-posta, telefon ve adres için Ayarlar > Tema\'daki iletişim bilgileri kullanılır.')
                ->fillForm(fn () => collect(Yasal::FIRMA)->mapWithKeys(fn ($v, $k) => [$k => (string) config('settings.yasal_' . $k, '')])->all())
                ->schema(collect(Yasal::FIRMA)->map(fn ($v, $k) => ($k === 'adres' ? Textarea::make($k)->rows(2) : TextInput::make($k)->maxLength(250)
                    ->email(in_array($k, ['eposta', 'kvkk_eposta', 'abuse_eposta'], true)))
                    ->label($v[0])->helperText($v[1])->placeholder(Yasal::firma($k) ?: null))->values()->all())
                ->modalSubmitActionLabel('Kaydet')
                ->action(function (array $data) {
                    Yasal::firmaKaydet($data);
                    Notification::make()->title('Firma bilgileri kaydedildi')->success()->send();
                }),
            CreateAction::make()->label('Yeni metin'),
        ];
    }
}
