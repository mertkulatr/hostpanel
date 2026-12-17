<?php

namespace Paymenter\Extensions\Others\Ekip\Models;

use App\Models\User;
use Illuminate\Database\Eloquent\Model;

class Mesaj extends Model
{
    protected $table = 'ext_ekip_mesajlar';

    protected $guarded = ['id'];

    protected $casts = ['duzenlendi_at' => 'datetime', 'silindi_at' => 'datetime'];

    public function sohbet()
    {
        return $this->belongsTo(Sohbet::class, 'sohbet_id');
    }

    public function user()
    {
        return $this->belongsTo(User::class);
    }

    public function yanit()
    {
        return $this->belongsTo(Mesaj::class, 'yanit_id');
    }

    public function ekler()
    {
        return $this->hasMany(Ek::class, 'sahip_id')->where('sahip_tur', 'mesaj');
    }

    public function tepkiler()
    {
        return $this->hasMany(Tepki::class, 'hedef_id')->where('hedef_tur', 'mesaj');
    }
}
