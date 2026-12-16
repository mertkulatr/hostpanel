<?php

namespace Paymenter\Extensions\Others\Yasal\Admin\Resources\MetinResource\Pages;

use Filament\Actions\Action;
use Filament\Actions\DeleteAction;
use Filament\Resources\Pages\EditRecord;
use Illuminate\Support\HtmlString;
use Paymenter\Extensions\Others\Yasal\Admin\Resources\MetinResource;

class EditMetin extends EditRecord
{
    protected static string $resource = MetinResource::class;

    protected function getHeaderActions(): array
    {
        return [
            Action::make('view')->label('Sitede görüntüle')->icon('ri-external-link-line')->color('gray')->url(fn () => $this->record->url(), true),
            Action::make('surumler')->label('Sürümler')->icon('ri-history-line')->color('gray')
                ->modalHeading('Sürüm geçmişi')->modalSubmitAction(false)->modalCancelActionLabel('Kapat')
                ->modalContent(fn () => new HtmlString('<ul style="display:flex;flex-direction:column;gap:.5rem">' . $this->record->surumler()->get()->map(fn ($s) => '<li><a target="_blank" style="color:rgb(var(--primary-600));font-weight:600" href="'
                    . e($this->record->url() . '?surum=' . $s->surum) . '">Sürüm ' . $s->surum . '</a> · ' . e($s->created_at?->translatedFormat('d M Y H:i'))
                    . ' · ' . \Paymenter\Extensions\Others\Yasal\Models\Onay::where('metin_id', $this->record->id)->where('surum', $s->surum)->count() . ' onay</li>')->implode('') . '</ul>')),
            DeleteAction::make(),
        ];
    }

    protected function getSavedNotificationTitle(): ?string
    {
        return 'Kaydedildi. Güncel sürüm: ' . $this->record->surum;
    }
}
