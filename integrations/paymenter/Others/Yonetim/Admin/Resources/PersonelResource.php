<?php

namespace Paymenter\Extensions\Others\Yonetim\Admin\Resources;

use App\Admin\Resources\UserResource;
use App\Models\Role;
use App\Models\User;
use Filament\Actions\Action;
use Filament\Actions\CreateAction;
use Filament\Forms\Components\Select;
use Filament\Forms\Components\TextInput;
use Filament\Notifications\Notification;
use Filament\Resources\Resource;
use Filament\Schemas\Schema;
use Filament\Tables\Columns\TextColumn;
use Filament\Tables\Filters\SelectFilter;
use Filament\Tables\Table;
use Illuminate\Database\Eloquent\Builder;
use Illuminate\Support\Facades\Auth;
use Illuminate\Support\Facades\Hash;
use Paymenter\Extensions\Others\Yonetim\Admin\Resources\PersonelResource\Pages\ListPersonel;

/**
 * Kullanıcılar (firma çalışanları): rolü olan hesaplar. "Müşteriler" menüsü (çekirdeğin Users kaynağı)
 * yalnızca rolü olmayan hesapları gösterir; personel buradan eklenir, rolü değiştirilir ya da personellikten çıkarılır.
 */
class PersonelResource extends Resource
{
    protected static ?string $model = User::class;

    protected static ?string $slug = 'kullanicilar';

    protected static ?string $modelLabel = 'kullanıcı';

    protected static ?string $pluralModelLabel = 'Kullanıcılar';

    protected static ?string $navigationLabel = 'Kullanıcılar';

    protected static string|\BackedEnum|null $navigationIcon = 'ri-user-star-line';

    protected static string|\BackedEnum|null $activeNavigationIcon = 'ri-user-star-fill';

    protected static string|\UnitEnum|null $navigationGroup = 'Configuration';

    protected static ?int $navigationSort = -1;

    protected static bool $isGloballySearchable = false;

    public static function canViewAny(): bool
    {
        return (bool) Auth::user()?->hasPermission('admin.users.viewAny');
    }

    public static function canCreate(): bool
    {
        return false; // oluşturma, rol atama yetkisiyle başlık eylemlerinden yapılır
    }

    private static function rolYetkisi(): bool
    {
        return (bool) Auth::user()?->hasPermission('admin.roles.update') && (bool) Auth::user()?->hasPermission('admin.users.update');
    }

    public static function getEloquentQuery(): Builder
    {
        return parent::getEloquentQuery()->whereNotNull('role_id')->with('role');
    }

    public static function getNavigationBadge(): ?string
    {
        return (string) User::whereNotNull('role_id')->count();
    }

    public static function table(Table $table): Table
    {
        return $table
            ->columns([
                TextColumn::make('first_name')->label('Ad')->searchable()->sortable()
                    ->formatStateUsing(fn (User $r) => $r->name),
                TextColumn::make('email')->label('E-posta')->searchable()->sortable()->copyable(),
                TextColumn::make('role.name')->label('Rol')->badge()->color('primary')->sortable(),
                TextColumn::make('tickets_assigned')->label('Üzerindeki açık talepler')
                    ->state(fn (User $r) => \App\Models\Ticket::where('assigned_to', $r->id)->where('status', '!=', 'closed')->count())
                    ->alignCenter(),
                TextColumn::make('created_at')->label('Eklenme')->date('d M Y')->sortable()->toggleable(isToggledHiddenByDefault: true),
            ])
            ->filters([
                SelectFilter::make('role_id')->label('Rol')->relationship('role', 'name')->preload(),
            ])
            ->recordUrl(fn (User $r) => Auth::user()?->hasPermission('admin.users.update') ? UserResource::getUrl('edit', ['record' => $r]) : null)
            ->recordActions([
                Action::make('rol')->label('Rolü değiştir')->icon('ri-shield-user-line')
                    ->visible(fn () => self::rolYetkisi())
                    ->fillForm(fn (User $r) => ['role_id' => $r->role_id])
                    ->schema([self::rolSecimi()])
                    ->action(function (array $data, User $r) {
                        $r->update(['role_id' => $data['role_id']]);
                        Notification::make()->title('Rol güncellendi')->success()->send();
                    }),
                Action::make('cikar')->label('Personellikten çıkar')->icon('ri-user-unfollow-line')->color('danger')
                    ->visible(fn (User $r) => self::rolYetkisi() && $r->id !== Auth::id())
                    ->requiresConfirmation()
                    ->modalHeading('Personellikten çıkar')
                    ->modalDescription(fn (User $r) => "{$r->name} artık yönetim paneline giremeyecek ve Müşteriler listesinde görünecek. Hesabı silinmez.")
                    ->modalSubmitActionLabel('Çıkar')
                    ->action(function (User $r) {
                        $r->update(['role_id' => null]);
                        Notification::make()->title('Kullanıcı personellikten çıkarıldı')->success()->send();
                    }),
            ])
            ->defaultSort('first_name')
            ->emptyStateHeading('Henüz personel yok')
            ->emptyStateDescription('Sağ üstteki düğmelerle yeni personel ekleyin ya da mevcut bir müşteriyi personel yapın.');
    }

    private static function rolSecimi(): Select
    {
        return Select::make('role_id')->label('Rol')->required()
            ->options(fn () => Role::orderBy('name')->pluck('name', 'id'));
    }

    /** Liste sayfasının başlık düğmeleri. */
    public static function ustEylemler(): array
    {
        return [
            Action::make('mevcut')->label('Müşteriyi personel yap')->icon('ri-user-shared-line')->color('gray')
                ->visible(fn () => self::rolYetkisi())
                ->schema([
                    Select::make('user_id')->label('Kullanıcı')->required()->searchable()
                        ->getSearchResultsUsing(fn (string $search) => User::whereNull('role_id')
                            ->where(fn ($w) => $w->where('email', 'like', "%{$search}%")->orWhere('first_name', 'like', "%{$search}%")->orWhere('last_name', 'like', "%{$search}%"))
                            ->limit(20)->get()->mapWithKeys(fn ($u) => [$u->id => "{$u->name} ({$u->email})"]))
                        ->getOptionLabelUsing(fn ($value) => ($u = User::find($value)) ? "{$u->name} ({$u->email})" : null),
                    self::rolSecimi(),
                ])
                ->action(function (array $data) {
                    User::whereKey($data['user_id'])->whereNull('role_id')->update(['role_id' => $data['role_id']]);
                    Notification::make()->title('Kullanıcı personel yapıldı')->success()->send();
                }),
            CreateAction::make()->label('Yeni personel')->icon('ri-user-add-line')
                ->visible(fn () => self::rolYetkisi() && Auth::user()?->hasPermission('admin.users.create'))
                ->authorize(fn () => self::rolYetkisi() && Auth::user()?->hasPermission('admin.users.create'))
                ->modalHeading('Yeni personel')
                ->schema([
                    TextInput::make('first_name')->label('Ad')->required()->maxLength(255),
                    TextInput::make('last_name')->label('Soyad')->required()->maxLength(255),
                    TextInput::make('email')->label('E-posta')->email()->required()->unique('users', 'email'),
                    TextInput::make('password')->label('Şifre')->password()->revealable()->required()->minLength(10)
                        ->dehydrateStateUsing(fn (string $state) => Hash::make($state)),
                    self::rolSecimi(),
                ])
                ->mutateDataUsing(fn (array $data) => $data + ['email_verified_at' => now()])
                ->successNotificationTitle('Personel eklendi'),
        ];
    }

    public static function getPages(): array
    {
        return ['index' => ListPersonel::route('/')];
    }
}
