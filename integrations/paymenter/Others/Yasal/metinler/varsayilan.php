<?php

// İlk kurulumda yüklenen yasal metinler. Sonrasında Yönetim > Yasal metinler bölümünden düzenlenir.
return [
    ['slug' => 'hosting-hizmet-sozlesmesi', 'baslik' => 'Hosting Hizmet Sözleşmesi', 'dosya' => 'hosting-hizmet-sozlesmesi.html', 'siparis_onay' => true,
        'ozet' => 'Web hosting, e-posta hosting ve ilgili hizmetlerin satışı, ödeme, yenileme, askıya alma, fesih ve sorumluluk esasları.'],
    ['slug' => 'kullanim-politikasi', 'baslik' => 'Hizmet Kullanım Politikası', 'dosya' => 'kullanim-politikasi.html', 'siparis_onay' => true,
        'ozet' => 'Yasaklı kullanımlar, kötüye kullanım (abuse) bildirimleri ve ihlal halinde uygulanacak yaptırımlar.'],
    ['slug' => 'aydinlatma-metni', 'baslik' => 'KVKK Aydınlatma Metni', 'dosya' => 'aydinlatma-metni.html', 'siparis_onay' => false, 'siparis_bilgi' => true,
        'ozet' => 'Müşteri ve ziyaretçilerin kişisel verilerinin hangi amaçla, hangi hukuki sebeple işlendiği ve haklarınız.'],
    ['slug' => 'kisisel-verilerin-islenmesi-taahhutnamesi', 'baslik' => 'Kişisel Verilerin İşlenmesine İlişkin Taahhütname', 'dosya' => 'veri-isleyen-taahhutnamesi.html', 'siparis_onay' => false,
        'ozet' => 'Müşterinin hizmetlerimizde barındırdığı kişisel veriler bakımından veri işleyen sıfatıyla taahhütlerimiz.'],
    ['slug' => 'kvkk-politikasi', 'baslik' => 'Kişisel Verilerin Korunması Politikası ve Başvuru', 'dosya' => 'kvkk-politikasi.html', 'siparis_onay' => false,
        'ozet' => 'Kişisel verilerin korunması ilkeleri, saklama ve imha süreleri, ilgili kişi başvuru yolları.'],
    ['slug' => 'cerez-politikasi', 'baslik' => 'Çerez Politikası', 'dosya' => 'cerez-politikasi.html', 'siparis_onay' => false,
        'ozet' => 'Sitemizde kullanılan çerezler ve tercihlerinizi nasıl yönetebileceğiniz.'],
    // Taslak olarak eklenir: firma bilgileri girilip içerik gözden geçirildikten sonra "Yayında" yapılır
    ['slug' => 'on-bilgilendirme-formu', 'baslik' => 'Ön Bilgilendirme Formu', 'dosya' => 'on-bilgilendirme-formu.html', 'siparis_onay' => true, 'taslak' => true,
        'ozet' => 'Tüketicilere mesafeli satıştan önce verilmesi gereken bilgiler: hizmet, satıcı, fiyat, ödeme, cayma hakkı ve başvuru yolları.'],
    ['slug' => 'iptal-cayma-iade', 'baslik' => 'İptal, Cayma ve İade Koşulları', 'dosya' => 'iptal-cayma-iade.html', 'siparis_onay' => false, 'taslak' => true,
        'ozet' => 'Hizmetin iptali, 14 günlük cayma hakkı, dönem içinde fesih ve ücret iadesi; örnek cayma formu.'],
    ['slug' => 'iletisim', 'baslik' => 'İletişim', 'dosya' => 'iletisim.html', 'siparis_onay' => false, 'taslak' => true,
        'ozet' => 'Hizmet sağlayıcının tanıtıcı bilgileri, içerik/kötüye kullanım bildirimi ve şikâyet yolları.'],
];
