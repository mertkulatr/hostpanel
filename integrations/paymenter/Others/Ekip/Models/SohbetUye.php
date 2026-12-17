<?php

namespace Paymenter\Extensions\Others\Ekip\Models;

use App\Models\User;
use Illuminate\Database\Eloquent\Model;

class SohbetUye extends Model
{
    protected $table = 'ext_ekip_sohbet_uyeleri';

    protected $guarded = ['id'];

    protected $casts = ['yonetici' => 'boolean', 'sessiz' => 'boolean'];

    public function sohbet()
    {
        return $this->belongsTo(Sohbet::class, 'sohbet_id');
    }

    public function user()
    {
        return $this->belongsTo(User::class);
    }
}
