<?php

namespace Paymenter\Extensions\Others\Ekip\Models;

use App\Models\User;
use Illuminate\Database\Eloquent\Model;

class Yorum extends Model
{
    protected $table = 'ext_ekip_yorumlar';

    protected $guarded = ['id'];

    public function user()
    {
        return $this->belongsTo(User::class);
    }

    public function gonderi()
    {
        return $this->belongsTo(Gonderi::class, 'gonderi_id');
    }

    public function tepkiler()
    {
        return $this->hasMany(Tepki::class, 'hedef_id')->where('hedef_tur', 'yorum');
    }
}
