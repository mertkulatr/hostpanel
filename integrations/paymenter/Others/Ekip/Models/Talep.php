<?php

namespace Paymenter\Extensions\Others\Ekip\Models;

use App\Models\Ticket;
use App\Models\User;
use Illuminate\Database\Eloquent\Builder;
use Illuminate\Database\Eloquent\Model;
use Paymenter\Extensions\Others\Ekip\Ekip;

/** Departmanlar arası (iç) talep. */
class Talep extends Model
{
    protected $table = 'ext_ekip_talepler';

    protected $guarded = ['id'];

    protected $casts = ['cozuldu_at' => 'datetime'];

    public const DURUMLAR = ['acik' => 'Açık', 'islemde' => 'İşlemde', 'beklemede' => 'Beklemede', 'cozuldu' => 'Çözüldü'];

    public const DURUM_RENK = ['acik' => 'success', 'islemde' => 'info', 'beklemede' => 'warning', 'cozuldu' => 'gray'];

    public const ONCELIKLER = ['dusuk' => 'Düşük', 'normal' => 'Normal', 'yuksek' => 'Yüksek', 'acil' => 'Acil'];

    public const ONCELIK_RENK = ['dusuk' => 'gray', 'normal' => 'info', 'yuksek' => 'warning', 'acil' => 'danger'];

    public function olusturan()
    {
        return $this->belongsTo(User::class, 'olusturan_id');
    }

    public function departmanlar()
    {
        return $this->belongsToMany(Departman::class, 'ext_ekip_talep_departman', 'talep_id', 'departman_id');
    }

    public function kisiler()
    {
        return $this->belongsToMany(User::class, 'ext_ekip_talep_kisi', 'talep_id', 'user_id');
    }

    public function mesajlar()
    {
        return $this->hasMany(TalepMesaj::class, 'talep_id')->orderBy('id');
    }

    public function ticket()
    {
        return $this->belongsTo(Ticket::class, 'ticket_id');
    }

    /** Kullanıcının görebileceği talepler: açtığı, eklendiği ya da departmanına gelenler. */
    public function scopeGorunur(Builder $q, int $uid): Builder
    {
        if (Ekip::yetkili('admin.ekip.talepler', $uid)) {
            return $q;
        }

        return $q->where(fn ($w) => $w->where('olusturan_id', $uid)
            ->orWhereHas('kisiler', fn ($k) => $k->where('users.id', $uid))
            ->orWhereHas('departmanlar', fn ($d) => $d->whereIn('ext_ekip_departmanlar.id', Ekip::departmanIdleri($uid) ?: [0])));
    }

    public function gorebilir(int $uid): bool
    {
        return static::whereKey($this->id)->gorunur($uid)->exists();
    }

    /** Talebe dahil herkes (açan, eklenen kişiler, departman üyeleri). */
    public function ilgiliIdler(): array
    {
        $ids = array_merge(
            [$this->olusturan_id],
            $this->kisiler()->pluck('users.id')->all(),
            Uye::whereIn('departman_id', $this->departmanlar()->pluck('ext_ekip_departmanlar.id'))->pluck('user_id')->all(),
        );

        return array_values(array_unique(array_map('intval', $ids)));
    }

    public function sistemNotu(string $metin, ?int $uid = null): TalepMesaj
    {
        $m = $this->mesajlar()->create(['user_id' => $uid, 'tur' => 'sistem', 'metin' => $metin]);
        $this->touch();

        return $m;
    }
}
