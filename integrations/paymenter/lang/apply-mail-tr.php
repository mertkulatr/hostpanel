<?php
// Bildirim (e-posta + panel) şablonlarını Türkçeye çevirir. Blade ifadelerine dokunmaz; tekrar çalıştırılabilir.
// Kullanım: sudo -u www-data php apply-mail-tr.php /var/www/paymenter
$P = $argv[1] ?? '/var/www/paymenter';
require "$P/vendor/autoload.php";
$app = require "$P/bootstrap/app.php";
$app->make(Illuminate\Contracts\Console\Kernel::class)->bootstrap();
use Illuminate\Support\Facades\DB;

$common = [
    '|   Item   | Quantity |  Price   |' => '|   Kalem   | Adet |  Fiyat   |',
    '**Service details**' => '**Hizmet bilgileri**', '- Name: ' => '- Ad: ', 'Total amount: ' => 'Toplam tutar: ',
    'Please pay the invoice to avoid service interruptions.' => 'Hizmetinizin kesintiye uğramaması için lütfen faturayı ödeyin.',
];
$t = [
    'new_login_detected' => ['Yeni giriş algılandı', 'Yeni giriş algılandı', [
        '# New login detected' => '# Yeni giriş algılandı', 'A new login was detected on your account.' => 'Hesabınızda yeni bir giriş algılandı.',
        '- Device: ' => '- Cihaz: ', '- Time: ' => '- Zaman: ', '**If this was you**' => '**Giriş yapan sizseniz**',
        'You can ignore this message, there is no need to take any action.' => 'Bu mesajı dikkate almayabilirsiniz, bir şey yapmanıza gerek yok.',
        "**If this wasn't you**" => '**Giriş yapan siz değilseniz**', 'Please reset your password [here]' => 'Lütfen şifrenizi [buradan] sıfırlayın',
        'A new login was detected on your account from IP: ' => 'Hesabınıza yeni giriş yapıldı. IP: ', ' using ' => ', cihaz: ', ' at ' => ', zaman: ',
    ]],
    'new_invoice_created' => ['Yeni fatura oluşturuldu', 'Yeni fatura oluşturuldu', [
        '# New invoice created' => '# Yeni fatura oluşturuldu', 'A new invoice was created on your account.' => 'Hesabınızda yeni bir fatura oluşturuldu.',
        'Go to invoice' => 'Faturayı görüntüle', 'You have a active subscription, the invoice will be automatically paid.' => 'Aktif aboneliğiniz olduğu için fatura otomatik ödenecek.',
        'A new invoice was created on your account with total amount: ' => 'Hesabınızda yeni bir fatura oluşturuldu. Toplam tutar: ',
    ]],
    'invoice_paid' => ['Fatura ödendi', 'Fatura ödendi', [
        '# Invoice paid' => '# Fatura ödendi', 'Your invoice has been successfully paid.' => 'Faturanız başarıyla ödendi.',
        'You can view your invoice details by clicking the button below.' => 'Fatura ayrıntılarını aşağıdaki düğmeden görüntüleyebilirsiniz.',
        'View Invoice' => 'Faturayı görüntüle', 'Your invoice #' => '#', ' has been successfully paid with total amount: ' => ' numaralı faturanız ödendi. Tutar: ',
    ]],
    'invoice_payment_failed' => ['Fatura ödemesi başarısız', 'Fatura ödemesi başarısız', [
        '# Invoice payment failed' => '# Fatura ödemesi başarısız', 'Your invoice payment has failed.' => 'Fatura ödemeniz gerçekleşmedi.',
        'Pay Invoice' => 'Faturayı öde', 'Your invoice #' => '#', ' payment has failed. ' => ' numaralı faturanızın ödemesi gerçekleşmedi. ',
    ]],
    'new_order_created' => ['Yeni sipariş oluşturuldu', 'Yeni sipariş oluşturuldu', [
        '# New order created' => '# Yeni sipariş oluşturuldu', 'A new order was created on your account.' => 'Hesabınızda yeni bir sipariş oluşturuldu.',
        '**Order details**' => '**Sipariş ayrıntıları**',
    ]],
    'new_server_created' => ['Hizmetiniz aktif edildi', 'Hizmetiniz aktif edildi', [
        '# Service activated' => '# Hizmetiniz aktif edildi', 'Your service has been activated.' => 'Hizmetiniz aktif edildi.',
        '**Service information**' => '**Hizmet bilgileri**', 'Your service ' => 'Hizmetiniz ', ' has been activated.' => ' aktif edildi.',
    ]],
    'server_suspended' => ['Hizmetiniz askıya alındı', 'Hizmetiniz askıya alındı', [
        '# Service suspended' => '# Hizmetiniz askıya alındı', 'Your service has been suspended due to a payment failure.' => 'Ödeme yapılmadığı için hizmetiniz askıya alındı.',
        'Please pay the invoice to reactivate the service.' => 'Hizmeti yeniden açmak için lütfen faturayı ödeyin.',
        'Your service ' => 'Hizmetiniz ', ' has been suspended due to a payment failure. ' => ' ödeme yapılmadığı için askıya alındı. ',
    ]],
    'server_terminated' => ['Hizmetiniz sonlandırıldı', 'Hizmetiniz sonlandırıldı', [
        '# Service terminated' => '# Hizmetiniz sonlandırıldı', 'Your service has been terminated.' => 'Hizmetiniz sonlandırıldı.',
        'Do you consider it a mistake?' => 'Bir hata olduğunu mu düşünüyorsunuz?', 'Contact us' => 'Bize ulaşın',
        'Your server ' => 'Hizmetiniz ', ' has been terminated.' => ' sonlandırıldı.',
    ]],
    'new_ticket_message' => ['[Talep #{{ $ticketMessage->ticket_id }}] Yeni yanıt', 'Destek talebinize yanıt geldi', [
        '# New ticket reply' => '# Destek talebinize yanıt geldi', ' replied to your ticket.' => ' destek talebinizi yanıtladı.',
        '**Message**' => '**Mesaj**', 'You have a new reply on your ticket #' => 'Destek talebinize yeni yanıt geldi: #',
    ]],
    'email_verification' => ['E-posta adresinizi doğrulayın', null, [
        '# Email verification' => '# E-posta doğrulama', 'Please verify your email address by clicking the link below.' => 'Lütfen aşağıdaki bağlantıya tıklayarak e-posta adresinizi doğrulayın.',
        'Verify email' => 'E-postamı doğrula', 'This link will expire in 60 minutes.' => 'Bu bağlantı 60 dakika geçerlidir.',
        'If you did not create an account, you can ignore this email.' => 'Hesap oluşturmadıysanız bu e-postayı dikkate almayın.',
    ]],
    'password_reset' => ['Şifre sıfırlama', null, [
        '# Password reset' => '# Şifre sıfırlama',
        'You are receiving this email because we received a password reset request for your account.' => 'Hesabınız için şifre sıfırlama isteği aldığımız için bu e-postayı alıyorsunuz.',
        '**Reset password**' => '**Şifreyi sıfırla**', 'Reset password' => 'Şifreyi sıfırla',
        'This password reset link will expire in 60 minutes.' => 'Bu bağlantı 60 dakika geçerlidir.',
        'If you did not request a password reset, no further action is required.' => 'Şifre sıfırlama istemediyseniz bir şey yapmanıza gerek yok.',
    ]],
    'service_cancellation_received' => ['İptal talebiniz alındı', 'İptal talebiniz alındı', [
        '# Server Cancellation Received' => '# İptal talebiniz alındı',
        "We're sorry to see you go! Your server cancellation has been successfully received." => 'Gitmenize üzüldük! Hizmet iptal talebiniz alındı.',
        '**Cancellation Details**' => '**İptal ayrıntıları**', '- Server: ' => '- Hizmet: ', '- Reason: ' => '- Neden: ', '- Requested at: ' => '- Talep zamanı: ',
        "format('F j, Y, g:i A')" => "translatedFormat('j F Y H:i')", "format('F j, Y')" => "translatedFormat('j F Y')",
        'Your server will remain active until ' => 'Hizmetiniz ', ' (end of your current billing period).' => ' tarihine (mevcut dönem sonuna) kadar aktif kalacak.',
        'Your server has been terminated immediately.' => 'Hizmetiniz hemen sonlandırıldı.',
        'Your server cancellation has been successfully received.' => 'Hizmet iptal talebiniz alındı.',
    ]],
];
foreach ($t as $key => [$subject, $title, $pairs]) {
    $row = DB::table('notification_templates')->where('key', $key)->first();
    if (!$row) continue;
    $pairs += $common;
    uksort($pairs, fn ($a, $b) => strlen($b) <=> strlen($a));
    $upd = ['subject' => $subject, 'body' => strtr($row->body, $pairs)];
    if ($title !== null) { $upd['in_app_title'] = $title; }
    if ($row->in_app_body) { $upd['in_app_body'] = strtr($row->in_app_body, $pairs); }
    DB::table('notification_templates')->where('id', $row->id)->update($upd);
    echo "$key\n";
}

// Hesabım > Bildirimler sayfasındaki tercih metinleri (yalnızca İngilizce varsayılan duruyorsa değişir)
$tercih = [
    'new_login_detected' => ['Alert me about new login attempts', 'Hesabıma yeni giriş yapıldığında haber ver'],
    'new_invoice_created' => ['Notify me about new invoices', 'Yeni fatura kesildiğinde haber ver'],
    'invoice_paid' => ['Notify me about successful payments', 'Ödemem alındığında haber ver'],
    'invoice_payment_failed' => ['Alert me about payment failures', 'Ödeme başarısız olduğunda haber ver'],
    'new_order_created' => ['Send me order confirmations', 'Sipariş onaylarını gönder'],
    'new_server_created' => ['Notify me about new service activations', 'Hizmetim açıldığında haber ver'],
    'server_suspended' => ['Alert me about service suspensions', 'Hizmetim askıya alındığında haber ver'],
    'server_terminated' => ['Alert me about service terminations', 'Hizmetim sonlandırıldığında haber ver'],
    'new_ticket_message' => ['Notify me about ticket replies', 'Destek talebime yanıt geldiğinde haber ver'],
    'service_cancellation_received' => ['Notify me about service cancellations', 'İptal talebim alındığında haber ver'],
];
foreach ($tercih as $key => [$en, $tr]) {
    $n = DB::table('notification_templates')->where('key', $key)
        ->where(fn ($q) => $q->whereNull('edit_preference_message')->orWhere('edit_preference_message', $en))
        ->update(['edit_preference_message' => $tr]);
    if ($n) echo "tercih: $key\n";
}

// Çeviriden önce oluşmuş, İngilizce kalmış panel bildirimleri (zil menüsü)
$eski = [
    'New login detected' => ['Yeni giriş algılandı', [
        '/^A new login was detected on your account from IP: (.*) using (.*) at (.*)\.$/s' => 'Hesabınıza yeni giriş yapıldı. IP: $1, cihaz: $2, zaman: $3.']],
    'New invoice created' => ['Yeni fatura oluşturuldu', [
        '/^A new invoice was created on your account with total amount: (.*)\.$/s' => 'Hesabınızda yeni bir fatura oluşturuldu. Toplam tutar: $1.']],
    'Invoice paid' => ['Fatura ödendi', [
        '/^Your invoice #(\d+) has been successfully paid with total amount: (.*)\.$/s' => '#$1 numaralı faturanız ödendi. Tutar: $2.']],
    'Invoice payment failed' => ['Fatura ödemesi başarısız', [
        '/^Your invoice #(\d+) payment has failed\..*$/s' => '#$1 numaralı faturanızın ödemesi gerçekleşmedi. Hizmetinizin kesintiye uğramaması için lütfen faturayı ödeyin.']],
    'New order created' => ['Yeni sipariş oluşturuldu', ['/^A new order was created on your account\.$/' => 'Hesabınızda yeni bir sipariş oluşturuldu.']],
    'Service activated' => ['Hizmetiniz aktif edildi', ['/^Your service (.*) has been activated\.$/s' => 'Hizmetiniz $1 aktif edildi.']],
    'Service suspended' => ['Hizmetiniz askıya alındı', [
        '/^Your service (.*) has been suspended.*$/s' => 'Hizmetiniz $1 ödeme yapılmadığı için askıya alındı. Hizmeti yeniden açmak için lütfen faturayı ödeyin.']],
    'Server terminated' => ['Hizmetiniz sonlandırıldı', ['/^Your server (.*) has been terminated\.$/s' => 'Hizmetiniz $1 sonlandırıldı.']],
    'New ticket reply' => ['Destek talebinize yanıt geldi', ['/^You have a new reply on your ticket #(\d+)\.$/' => 'Destek talebinize yeni yanıt geldi: #$1.']],
    'Service cancellation received' => ['İptal talebiniz alındı', ['/^Your server cancellation has been successfully received\.$/' => 'Hizmet iptal talebiniz alındı.']],
];
if (Illuminate\Support\Facades\Schema::hasTable('notifications')) {
    $n = 0;
    foreach ($eski as $en => [$tr, $re]) {
        foreach (DB::table('notifications')->where('title', $en)->get(['id', 'body']) as $row) {
            DB::table('notifications')->where('id', $row->id)
                ->update(['title' => $tr, 'body' => preg_replace(array_keys($re), array_values($re), $row->body)]);
            $n++;
        }
    }
    if ($n) echo "eski bildirim: $n\n";
}

// Paymenter'ın İngilizce varsayılan müşteri alanları (kayıt formu): yalnızca hâlâ varsayılan adındaysa Türkçeleştirilir
foreach (['phone' => ['Phone', 'Telefon'], 'company_name' => ['Company Name', 'Firma adı'], 'address' => ['Address', 'Adres'],
          'address2' => ['Address 2', 'Adres (devam)'], 'city' => ['City', 'İl'], 'state' => ['State', 'İlçe'],
          'zip' => ['ZIP', 'Posta kodu'], 'country' => ['Country', 'Ülke']] as $k => [$en, $tr]) {
    DB::table('custom_properties')->where('model', App\Models\User::class)->where('key', $k)->where('name', $en)->update(['name' => $tr]);
}

// Müşteri bilgisi: vergi dairesi ve vergi no / TC kimlik no (isteğe bağlı, faturada "Fatura Sahibi" altında görünür)
foreach (['tax_office' => ['Vergi dairesi', 'Kurumsal fatura için vergi dairesi.'],
          'tax_number' => ['Vergi no / TC kimlik no', 'Kurumsal ise vergi numarası, bireysel ise TC kimlik numarası.']] as $k => [$ad, $aciklama]) {
    if (!DB::table('custom_properties')->where('model', App\Models\User::class)->where('key', $k)->exists()) {
        DB::table('custom_properties')->insert(['name' => $ad, 'description' => $aciklama, 'key' => $k, 'type' => 'string',
            'model' => App\Models\User::class, 'validation' => 'nullable|max:100', 'allowed_values' => null,
            'non_editable' => 0, 'required' => 0, 'show_on_invoice' => 1]);
    }
}
