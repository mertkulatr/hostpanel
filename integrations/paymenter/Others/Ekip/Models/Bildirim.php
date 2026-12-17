<?php

namespace Paymenter\Extensions\Others\Ekip\Models;

use Illuminate\Database\Eloquent\Model;

class Bildirim extends Model
{
    protected $table = 'ext_ekip_bildirimler';

    protected $guarded = ['id'];

    protected $casts = ['okundu_at' => 'datetime'];

    public const IKONLAR = [
        'mesaj' => 'ri-chat-3-line', 'gonderi' => 'ri-megaphone-line', 'yorum' => 'ri-chat-quote-line',
        'talep' => 'ri-question-answer-line', 'not' => 'ri-sticky-note-line', 'departman' => 'ri-team-line',
    ];
}
