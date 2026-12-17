<?php

namespace Paymenter\Extensions\Others\Ekip\Admin\Resources\DepartmanResource\RelationManagers;

use Filament\Actions\CreateAction;
use Filament\Actions\DeleteAction;
use Filament\Actions\EditAction;
use Filament\Forms\Components\Select;
use Filament\Resources\RelationManagers\RelationManager;
use Filament\Schemas\Schema;
use Filament\Tables\Columns\TextColumn;
use Filament\Tables\Table;
use Illuminate\Database\Eloquent\Model;
use Paymenter\Extensions\Others\Ekip\Admin\Pages\Mesajlar;
use Paymenter\Extensions\Others\Ekip\Ekip;
use Paymenter\Extensions\Others\Ekip\Models\Unvan;
use Paymenter\Extensions\Others\Ekip\Models\Uye;

class UyelerRelationManager extends RelationManager
{
    protected static string $relationship = 'uyeler';

    protected static ?string $title = 'Üyeler';

    protected static ?string $modelLabel = 'üye';

    public static function getTitle(Model $ownerRecord, string $pageClass): string
    {
        return 'Üyeler (' . $ownerRecord->uyeler()->count() . ')';
    }

    public function form(Schema $schema): Schema
    {
        return $schema->columns(1)->components([
            Select::make('user_id')->label('Personel')->required()->searchable()
                ->options(fn (?Uye $record) => Ekip::personelSecenekleri(
                    $this->getOwnerRecord()->uyeler()->when($record, fn ($q) => $q->where('user_id', '!=', $record->user_id))->pluck('user_id')->all()
                ))
                ->disabledOn('edit')
                ->helperText('Yalnızca yönetim paneline erişimi olan personel listelenir (Kullanıcılar sayfası).'),
            Select::make('unvan_id')->label('Unvan')->placeholder('Unvansız')
                ->options(fn () => Unvan::orderBy('sira')->orderBy('ad')->get()->mapWithKeys(fn ($u) => [$u->id => $u->ad . ($u->yonetici ? ' (yönetici)' : '')]))
                ->helperText('Yönetici unvanlılar departmana duyuru yapabilir, departman sohbetini yönetir.'),
        ]);
    }

    public function table(Table $table): Table
    {
        return $table
            ->modifyQueryUsing(fn ($query) => $query->with(['user.role', 'unvan']))
            ->columns([
                TextColumn::make('user.first_name')->label('Ad')->formatStateUsing(fn (Uye $r) => $r->user?->name ?? 'Silinmiş kullanıcı')
                    ->description(fn (Uye $r) => $r->user?->email)->weight('medium'),
                TextColumn::make('unvan.ad')->label('Unvan')->badge()
                    ->color(fn (Uye $r) => $r->unvan?->renk ?? 'gray')->placeholder('Unvansız')
                    ->icon(fn (Uye $r) => $r->unvan?->yonetici ? 'ri-vip-crown-2-line' : null),
                TextColumn::make('user.role.name')->label('Panel rolü')->color('gray'),
                TextColumn::make('created_at')->label('Eklenme')->since(),
            ])
            ->defaultSort(fn ($query) => $query->orderByRaw('(select yonetici from ext_ekip_unvanlar where ext_ekip_unvanlar.id = ext_ekip_uyeler.unvan_id) desc')->orderBy('id'))
            ->headerActions([
                CreateAction::make()->label('Üye ekle')->icon('ri-user-add-line')->modalHeading('Departmana üye ekle')
                    ->after(fn (Uye $record) => Ekip::bildir([$record->user_id], 'departman', $this->getOwnerRecord()->ad . ' departmanına eklendiniz',
                        $record->unvan ? 'Unvan: ' . $record->unvan->ad : null, Mesajlar::getUrl(['sohbet' => $this->getOwnerRecord()->sohbet?->id]))),
            ])
            ->recordActions([
                EditAction::make()->label('Unvanı değiştir')->modalHeading('Unvanı değiştir'),
                DeleteAction::make()->label('Çıkar')->modalHeading('Departmandan çıkar')
                    ->modalDescription('Kişi departmandan ve departman sohbetinden çıkarılır.'),
            ])
            ->emptyStateHeading('Bu departmanda henüz kimse yok')
            ->emptyStateDescription('"Üye ekle" ile personel ekleyin.');
    }
}
