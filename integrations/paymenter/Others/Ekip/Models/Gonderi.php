<?php

namespace Paymenter\Extensions\Others\Ekip\Models;

use App\Models\User;
use Illuminate\Database\Eloquent\Builder;
use Illuminate\Database\Eloquent\Model;
use Paymenter\Extensions\Others\Ekip\Ekip;

/** Akış gönderisi (duyuru / bilgilendirme). Hedef departmanı yoksa herkese görünür. */
class Gonderi extends Model
{
    protected $table = 'ext_ekip_gonderiler';

    protected $guarded = ['id'];

    protected $casts = ['onemli' => 'boolean', 'sabit' => 'boolean'];

    public function user()
    {
        return $this->belongsTo(User::class);
    }

    public function departmanlar()
    {
        return $this->belongsToMany(Departman::class, 'ext_ekip_gonderi_departman', 'gonderi_id', 'departman_id');
    }

    public function yorumlar()
    {
        return $this->hasMany(Yorum::class, 'gonderi_id')->orderBy('id');
    }

    public function ekler()
    {
        return $this->hasMany(Ek::class, 'sahip_id')->where('sahip_tur', 'gonderi');
    }

    public function tepkiler()
    {
        return $this->hasMany(Tepki::class, 'hedef_id')->where('hedef_tur', 'gonderi');
    }

    /** Kullanıcının görebileceği gönderiler. */
    public function scopeGorunur(Builder $q, int $uid): Builder
    {
        if (Ekip::yetkili('admin.ekip.duyuru', $uid)) {
            return $q;
        }
        $deps = Ekip::departmanIdleri($uid, true);

        return $q->where(fn ($w) => $w->where('user_id', $uid)
            ->orWhereDoesntHave('departmanlar')
            ->orWhereHas('departmanlar', fn ($d) => $d->whereIn('ext_ekip_departmanlar.id', $deps ?: [0])));
    }

    public function gorebilir(int $uid): bool
    {
        return static::whereKey($this->id)->gorunur($uid)->exists();
    }

    public function duzenleyebilir(int $uid): bool
    {
        return $this->user_id === $uid || Ekip::yetkili('admin.ekip.duyuru', $uid);
    }
}
