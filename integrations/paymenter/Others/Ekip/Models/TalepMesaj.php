<?php

namespace Paymenter\Extensions\Others\Ekip\Models;

use App\Models\User;
use Illuminate\Database\Eloquent\Model;

class TalepMesaj extends Model
{
    protected $table = 'ext_ekip_talep_mesajlar';

    protected $guarded = ['id'];

    public function talep()
    {
        return $this->belongsTo(Talep::class, 'talep_id');
    }

    public function user()
    {
        return $this->belongsTo(User::class);
    }

    public function ekler()
    {
        return $this->hasMany(Ek::class, 'sahip_id')->where('sahip_tur', 'talep_mesaj');
    }
}
