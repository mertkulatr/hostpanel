<?php

namespace Paymenter\Extensions\Others\Ekip\Models;

use Illuminate\Database\Eloquent\Model;
use Illuminate\Support\Facades\Storage;
use Illuminate\Support\Number;
use Illuminate\Support\Str;
use Paymenter\Extensions\Others\Ekip\Ekip;

/** Mesaj, gönderi, talep ve not ekleri. Dosyalar storage/app/ekip altında, herkese kapalı saklanır. */
class Ek extends Model
{
    protected $table = 'ext_ekip_ekler';

    protected $guarded = ['id'];

    protected static function booted(): void
    {
        static::creating(fn (Ek $e) => $e->uuid ??= (string) Str::uuid());
        static::deleted(fn (Ek $e) => Storage::disk('local')->delete($e->yol));
    }

    public function resimMi(): bool
    {
        return in_array($this->mime, ['image/jpeg', 'image/png', 'image/gif', 'image/webp'], true);
    }

    public function url(bool $indir = false): string
    {
        return route('ekip.ek', ['ek' => $this->uuid] + ($indir ? ['indir' => 1] : []));
    }

    public function boyutMetni(): string
    {
        return Number::fileSize((int) $this->boyut, 1);
    }

    public function uzanti(): string
    {
        $e = strtoupper(pathinfo($this->ad, PATHINFO_EXTENSION));

        return $e !== '' ? mb_substr($e, 0, 4) : 'DOSYA';
    }

    /** Ekin bağlı olduğu kayda erişimi olan görebilir. */
    public function erisebilir(int $uid): bool
    {
        return match ($this->sahip_tur) {
            'mesaj' => (bool) Mesaj::find($this->sahip_id)?->sohbet?->uyeMi($uid),
            'gonderi' => (bool) Gonderi::find($this->sahip_id)?->gorebilir($uid),
            'talep_mesaj' => (bool) TalepMesaj::find($this->sahip_id)?->talep?->gorebilir($uid),
            'not' => Ekip::personelMi($uid),
            default => false,
        };
    }
}
