<?php

namespace Paymenter\Extensions\Others\Ekip\Admin\Resources;

use App\Models\Ticket;
use Filament\Forms\Components\FileUpload;
use Filament\Forms\Components\Select;
use Filament\Forms\Components\Textarea;
use Filament\Forms\Components\TextInput;
use Filament\Resources\Resource;
use Filament\Schemas\Components\Section;
use Filament\Schemas\Schema;
use Filament\Tables\Columns\TextColumn;
use Filament\Tables\Filters\SelectFilter;
use Filament\Tables\Table;
use Illuminate\Database\Eloquent\Builder;
use Illuminate\Database\Eloquent\Model;
use Illuminate\Support\Facades\Auth;
use Paymenter\Extensions\Others\Ekip\Admin\Resources\TalepResource\Pages;
use Paymenter\Extensions\Others\Ekip\Ekip;
use Paymenter\Extensions\Others\Ekip\Models\Departman;
use Paymenter\Extensions\Others\Ekip\Models\Talep;

/** Departmanlar arası iç talepler: bir departmandan diğerine soru / iş isteği; çözüldüğünde bilgi notu kalır. */
class TalepResource extends Resource
{
    protected static ?string $model = Talep::class;

    protected static ?string $slug = 'ekip/ic-talepler';

    protected static ?string $modelLabel = 'iç talep';

    protected static ?string $pluralModelLabel = 'İç talepler';

    protected static ?string $navigationLabel = 'İç talepler';

    protected static string|\BackedEnum|null $navigationIcon = 'ri-question-answer-line';

    protected static string|\BackedEnum|null $activeNavigationIcon = 'ri-question-answer-fill';

    protected static string|\UnitEnum|null $navigationGroup = Ekip::GRUP;

    protected static ?int $navigationSort = 3;

    protected static ?string $recordTitleAttribute = 'konu';

    public static function canViewAny(): bool
    {
        return Ekip::personelMi((int) Auth::id());
    }

    public static function canCreate(): bool
    {
        return self::canViewAny();
    }

    public static function canView(Model $record): bool
    {
        return $record->gorebilir((int) Auth::id());
    }

    public static function canEdit(Model $record): bool
    {
        return false; // düzenleme talep sayfasındaki eylemlerle yapılır
    }

    public static function canDelete(Model $record): bool
    {
        return Ekip::yetkili('admin.ekip.talepler') || $record->olusturan_id === (int) Auth::id();
    }

    public static function getEloquentQuery(): Builder
    {
        return parent::getEloquentQuery()->gorunur((int) Auth::id());
    }

    public static function getGloballySearchableAttributes(): array
    {
        return ['konu', 'cozum'];
    }

    /** Bana gelen ve henüz ele alınmamış (açık) talepler. */
    public static function getNavigationBadge(): ?string
    {
        $uid = (int) Auth::id();
        if (!$uid) {
            return null;
        }
        $n = Talep::where('durum', 'acik')->where('olusturan_id', '!=', $uid)
            ->where(fn ($w) => $w->whereHas('kisiler', fn ($k) => $k->where('users.id', $uid))
                ->orWhereHas('departmanlar', fn ($d) => $d->whereIn('ext_ekip_departmanlar.id', Ekip::departmanIdleri($uid) ?: [0])))
            ->count();

        return $n ? (string) $n : null;
    }

    public static function getNavigationBadgeColor(): ?string
    {
        return 'warning';
    }

    public static function departmanSecenekleri(): array
    {
        return Departman::secenekler(fn ($q) => $q->where('talep_alir', true));
    }

    public static function form(Schema $schema): Schema
    {
        return $schema->columns(1)->components([
            Section::make()->columns(2)->schema([
                TextInput::make('konu')->label('Konu')->required()->maxLength(200)->columnSpanFull()
                    ->placeholder('ör. Müşterinin alan adı DNS kayıtları kontrol edilebilir mi?'),
                Select::make('departmanlar')->label('Departman(lar)')->multiple()->required()->searchable()
                    ->options(fn () => self::departmanSecenekleri())
                    ->helperText('Talep seçilen departmanların tüm üyelerine gider. Sonradan değiştirebilir ya da departman ekleyebilirsiniz.'),
                Select::make('kisiler')->label('Ayrıca eklenecek kişiler')->multiple()->searchable()
                    ->options(fn () => Ekip::personelSecenekleri([(int) Auth::id()]))
                    ->helperText('İsteğe bağlı: departman dışından kişileri de dahil edin.'),
                Select::make('oncelik')->label('Öncelik')->options(Talep::ONCELIKLER)->default('normal')->required(),
                Select::make('ticket_id')->label('İlgili müşteri talebi')->searchable()->placeholder('Yok')
                    ->getSearchResultsUsing(fn (string $search) => Ticket::query()
                        ->where(fn ($w) => $w->where('subject', 'like', "%{$search}%")->orWhere('id', (int) ltrim($search, '#')))
                        ->orderByDesc('id')->limit(20)->get()->mapWithKeys(fn ($t) => [$t->id => "#{$t->id} {$t->subject}"]))
                    ->getOptionLabelUsing(fn ($value) => ($t = Ticket::find($value)) ? "#{$t->id} {$t->subject}" : null)
                    ->helperText('Bir müşteri talebiyle ilgiliyse seçin; müşteri talebinin sayfasında da görünür.'),
                Textarea::make('mesaj')->label('Açıklama')->required()->rows(6)->maxLength(10000)->columnSpanFull(),
                FileUpload::make('ekler')->label('Ekler')->multiple()->disk('local')->directory('ekip/yukleme')->visibility('private')
                    ->storeFileNamesIn('ek_adlari')->maxFiles(10)->maxSize(Ekip::MAKS_MB * 1024)->columnSpanFull()
                    ->acceptedFileTypes(['image/jpeg', 'image/png', 'image/gif', 'image/webp', 'application/pdf', 'text/plain', 'text/csv',
                        'application/vnd.openxmlformats-officedocument.wordprocessingml.document', 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
                        'application/vnd.oasis.opendocument.text', 'application/vnd.oasis.opendocument.spreadsheet', 'video/mp4', 'video/webm'])
                    ->helperText('Resim, PDF, metin, Word/Excel, video. Dosya başına en fazla 10 MB.'),
            ]),
        ]);
    }

    public static function table(Table $table): Table
    {
        return $table
            ->modifyQueryUsing(fn ($query) => $query->with(['departmanlar', 'olusturan', 'kisiler'])->withCount('mesajlar'))
            ->columns([
                TextColumn::make('id')->label('No')->prefix('#')->sortable(),
                TextColumn::make('konu')->label('Konu')->searchable(['konu', 'cozum'])->weight('medium')->limit(70)
                    ->description(fn (Talep $r) => $r->durum === 'cozuldu' && $r->cozum ? '✓ ' . \Illuminate\Support\Str::limit($r->cozum, 90) : null)
                    ->icon(fn (Talep $r) => $r->ticket_id ? 'ri-customer-service-2-line' : null)
                    ->tooltip(fn (Talep $r) => $r->ticket_id ? 'Müşteri talebi #' . $r->ticket_id . ' ile ilgili' : null),
                TextColumn::make('departmanlar.ad')->label('Departman')->badge()->color('primary'),
                TextColumn::make('durum')->label('Durum')->badge()
                    ->formatStateUsing(fn ($state) => Talep::DURUMLAR[$state] ?? $state)
                    ->color(fn ($state) => Talep::DURUM_RENK[$state] ?? 'gray'),
                TextColumn::make('oncelik')->label('Öncelik')->badge()
                    ->formatStateUsing(fn ($state) => Talep::ONCELIKLER[$state] ?? $state)
                    ->color(fn ($state) => Talep::ONCELIK_RENK[$state] ?? 'gray'),
                TextColumn::make('olusturan.first_name')->label('Açan')->formatStateUsing(fn (Talep $r) => $r->olusturan?->name),
                TextColumn::make('mesajlar_count')->label('Mesaj')->alignCenter()->color('gray'),
                TextColumn::make('updated_at')->label('Son hareket')->since()->sortable(),
            ])
            ->filters([
                SelectFilter::make('durum')->label('Durum')->options(Talep::DURUMLAR),
                SelectFilter::make('oncelik')->label('Öncelik')->options(Talep::ONCELIKLER),
                SelectFilter::make('departman')->label('Departman')->options(fn () => Departman::secenekler())
                    ->query(fn (Builder $query, array $data) => $data['value']
                        ? $query->whereHas('departmanlar', fn ($d) => $d->where('ext_ekip_departmanlar.id', $data['value'])) : $query),
            ])
            ->recordUrl(fn (Talep $r) => self::getUrl('view', ['record' => $r]))
            ->defaultSort('updated_at', 'desc')
            ->emptyStateHeading('İç talep yok')
            ->emptyStateDescription('Başka bir departmandan bilgi ya da iş istemek için "Yeni iç talep" ile başlayın.')
            ->paginated([25, 50, 100]);
    }

    public static function getPages(): array
    {
        return [
            'index' => Pages\ListTalepler::route('/'),
            'create' => Pages\CreateTalep::route('/yeni'),
            'view' => Pages\GosterTalep::route('/{record}'),
        ];
    }
}
