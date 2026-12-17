<?php

namespace Paymenter\Extensions\Others\Ekip\Models;

use App\Models\User;
use Illuminate\Database\Eloquent\Model;

class Departman extends Model
{
    protected $table = 'ext_ekip_departmanlar';

    protected $guarded = ['id'];

    protected $casts = ['musteri_destegi' => 'boolean', 'talep_alir' => 'boolean', 'sira' => 'integer'];

    protected static function booted(): void
    {
        // her departmanın kendi sohbet grubu vardır; adı departmanla birlikte değişir
        static::created(function (Departman $d) {
            Sohbet::create(['tur' => 'grup', 'ad' => $d->ad, 'departman_id' => $d->id, 'aciklama' => 'Departman sohbeti: üyeler otomatik eklenir.']);
        });
        static::updated(function (Departman $d) {
            if ($d->wasChanged('ad')) {
                $d->sohbet()->update(['ad' => $d->ad]);
                // açık müşteri talepleri yeni departman adıyla eşleşmeye devam etsin
                \App\Models\Ticket::where('department', $d->getOriginal('ad'))->update(['department' => $d->ad]);
            }
        });
        static::saved(fn () => \Paymenter\Extensions\Others\Ekip\Ekip::destekDepartmanlariniEsitle());
        static::deleted(fn () => \Paymenter\Extensions\Others\Ekip\Ekip::destekDepartmanlariniEsitle());
    }

    public function ust()
    {
        return $this->belongsTo(Departman::class, 'ust_id');
    }

    public function altlar()
    {
        return $this->hasMany(Departman::class, 'ust_id')->orderBy('sira')->orderBy('ad');
    }

    public function uyeler()
    {
        return $this->hasMany(Uye::class, 'departman_id');
    }

    public function kullanicilar()
    {
        return $this->belongsToMany(User::class, 'ext_ekip_uyeler', 'departman_id', 'user_id')->withPivot('unvan_id');
    }

    public function sohbet()
    {
        return $this->hasOne(Sohbet::class, 'departman_id');
    }

    /** Departmanın yöneticileri (yönetici unvanlı üyeler). */
    public function yoneticiIdleri(): array
    {
        return $this->uyeler()->whereHas('unvan', fn ($q) => $q->where('yonetici', true))->pluck('user_id')->all();
    }

    /** Üst departman zinciriyle tam ad: "Teknik › Web Destek". */
    public function getTamAdAttribute(): string
    {
        $adlar = [$this->ad];
        $d = $this;
        $i = 0;
        while ($d->ust_id && $i++ < 10) {
            $d = $d->ust;
            if (!$d) {
                break;
            }
            array_unshift($adlar, $d->ad);
        }

        return implode(' › ', $adlar);
    }

    public static function secenekler(?callable $filtre = null): array
    {
        $q = static::query()->orderBy('sira')->orderBy('ad');
        if ($filtre) {
            $filtre($q);
        }

        return $q->get()->mapWithKeys(fn ($d) => [$d->id => $d->tam_ad])->all();
    }
}
