<?php

namespace Paymenter\Extensions\Others\Ekip\Models;

use Illuminate\Database\Eloquent\Model;

/** Kişisel ayarlar: bildirim sesi, masaüstü bildirimi, rahatsız etmeyin; çevrimiçi bilgisi. */
class Ayar extends Model
{
    protected $table = 'ext_ekip_ayarlar';

    protected $primaryKey = 'user_id';

    public $incrementing = false;

    protected $guarded = [];

    protected $casts = [
        'ses' => 'boolean', 'masaustu' => 'boolean', 'rahatsiz_etme' => 'boolean',
        'son_gorulme' => 'datetime', 'akis_goruldu_at' => 'datetime',
    ];

    public static function icin(int $uid): self
    {
        return static::firstOrCreate(['user_id' => $uid], ['ses' => true, 'masaustu' => false, 'rahatsiz_etme' => false]);
    }
}
