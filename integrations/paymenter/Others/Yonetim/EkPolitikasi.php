<?php

namespace Paymenter\Extensions\Others\Yonetim;

use App\Models\TicketMessageAttachment;
use App\Models\User;

/**
 * Destek eki erişimi. Çekirdek politika var olmayan "admin.tickets.view" yetkisini aradığı için
 * yalnızca tam yetkili yöneticiler ekleri açabiliyordu; talepleri görme yetkisi olan personel de açabilsin.
 */
class EkPolitikasi
{
    public function view(User $user, TicketMessageAttachment $attachment): bool
    {
        return $user->hasPermission('admin.tickets.viewAny')
            || $user->hasPermission('admin.tickets.view')
            || $user->id === $attachment->ticketMessage?->ticket?->user_id;
    }
}
