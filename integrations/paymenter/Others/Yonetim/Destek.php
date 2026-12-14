<?php

namespace Paymenter\Extensions\Others\Yonetim;

use App\Livewire\Tickets\Create;
use App\Livewire\Tickets\Show;
use App\Models\TicketMessageAttachment;
use Illuminate\Http\UploadedFile;
use Illuminate\Support\Number;
use ZipArchive;

/**
 * Destek talebi ekleri: güvenli dosya türleri (izin listesi + içerik denetimi) ve ekranda önizleme.
 * Paymenter'ın kaynak koduna dokunmaz: müşteri tarafındaki yüklemeler Livewire kancasıyla denetlenir,
 * önizleme /destek/ek/{uuid} adresinden yalnızca güvenli türler için "inline" sunulur.
 */
class Destek
{
    /** uzantı => kabul edilen gerçek (içerikten algılanan) MIME türleri */
    public const TURLER = [
        'jpg' => ['image/jpeg'], 'jpeg' => ['image/jpeg'], 'png' => ['image/png'], 'gif' => ['image/gif'], 'webp' => ['image/webp'],
        'pdf' => ['application/pdf'],
        'txt' => ['text/plain'], 'log' => ['text/plain'], 'csv' => ['text/plain', 'text/csv', 'application/csv'],
        'mp4' => ['video/mp4'], 'webm' => ['video/webm', 'audio/webm'], 'mov' => ['video/quicktime'],
        'mp3' => ['audio/mpeg', 'audio/mp3'], 'wav' => ['audio/x-wav', 'audio/wav', 'audio/vnd.wave'], 'ogg' => ['audio/ogg', 'video/ogg', 'application/ogg'],
        'docx' => ['application/vnd.openxmlformats-officedocument.wordprocessingml.document', 'application/zip'],
        'xlsx' => ['application/vnd.openxmlformats-officedocument.spreadsheetml.sheet', 'application/zip'],
        'odt' => ['application/vnd.oasis.opendocument.text', 'application/zip'],
        'ods' => ['application/vnd.oasis.opendocument.spreadsheet', 'application/zip'],
    ];

    public const MAKS_KB = 10240;

    public const MAKS_ADET = 10;

    /** Ekranda gösterilebilen türler (önizleme adresi yalnızca bunları sunar). */
    private const GOSTER = [
        'image/jpeg' => 'resim', 'image/png' => 'resim', 'image/gif' => 'resim', 'image/webp' => 'resim',
        'application/pdf' => 'pdf', 'text/plain' => 'metin', 'text/csv' => 'metin', 'application/csv' => 'metin',
        'video/mp4' => 'video', 'video/webm' => 'video', 'video/quicktime' => 'video', 'video/ogg' => 'video',
        'audio/mpeg' => 'ses', 'audio/mp3' => 'ses', 'audio/x-wav' => 'ses', 'audio/wav' => 'ses', 'audio/vnd.wave' => 'ses',
        'audio/ogg' => 'ses', 'application/ogg' => 'ses', 'audio/webm' => 'ses',
    ];

    public static function uzantilar(): array
    {
        return array_keys(self::TURLER);
    }

    public static function kabulMetni(): string
    {
        return 'Resim (JPG, PNG, GIF, WEBP), PDF, metin (TXT, LOG, CSV), video (MP4, WEBM, MOV), ses (MP3, WAV, OGG), Word/Excel (DOCX, XLSX, ODT, ODS)';
    }

    /** Müşteri yüklemelerini denetleyen Livewire kancası. */
    public static function kaydet(): void
    {
        \Livewire\on('call', function ($component, $method, $params, $context, $returnEarly) {
            if (!($component instanceof Create || $component instanceof Show)) {
                return;
            }
            if ($method === '_finishUpload') {
                // dosyalar yüklenir yüklenmez denetlenir; uygun olmayanlar atılır, uyarı ekranda görünür
                return function () use ($component) {
                    self::ayikla($component);
                };
            }
            if (in_array($method, ['create', 'save'], true) && !self::ayikla($component)) {
                $returnEarly();
            }
        });
    }

    /** Uygunsuz ekleri listeden çıkarır; hepsi uygunsa true. */
    private static function ayikla($component): bool
    {
        $files = is_array($component->attachments ?? null) ? $component->attachments : [];
        $ok = [];
        $hatalar = [];
        foreach ($files as $f) {
            if (!$f instanceof UploadedFile) {
                continue;
            }
            $hata = self::denetle($f);
            if ($hata === null) {
                $ok[] = $f;
            } else {
                $hatalar[] = $hata;
                try {
                    @unlink($f->getRealPath());
                } catch (\Throwable) {
                }
            }
        }
        if (count($ok) > self::MAKS_ADET) {
            $hatalar[] = 'En fazla ' . self::MAKS_ADET . ' dosya ekleyebilirsiniz.';
            $ok = array_slice($ok, 0, self::MAKS_ADET);
        }
        if (!$hatalar) {
            return true;
        }
        $component->attachments = $ok;
        $component->resetErrorBag('attachments');
        foreach ($hatalar as $h) {
            $component->addError('attachments', $h);
        }

        return false;
    }

    /** Dosya uygunsa null, değilse Türkçe hata metni döner. */
    public static function denetle(UploadedFile $f): ?string
    {
        $ad = $f->getClientOriginalName();
        $ext = strtolower($f->getClientOriginalExtension());
        $yol = $f->getRealPath();
        if (!isset(self::TURLER[$ext]) || !$yol || !is_file($yol)) {
            return "“{$ad}”: bu dosya türüne güvenlik nedeniyle izin verilmiyor. İzin verilenler: " . self::kabulMetni() . '.';
        }
        if ($f->getSize() > self::MAKS_KB * 1024) {
            return "“{$ad}”: dosya 10 MB'tan büyük olamaz.";
        }
        $mime = (string) (new \finfo(FILEINFO_MIME_TYPE))->file($yol);
        // metin dosyaları her zaman düz metin olarak sunulur; içerik HTML/betik gibi algılansa da zararsızdır
        $metin = in_array($ext, ['txt', 'log', 'csv'], true) && (str_starts_with($mime, 'text/') || in_array($mime, ['application/json', 'inode/x-empty', 'application/csv'], true));
        if (!$metin && !in_array($mime, self::TURLER[$ext], true)) {
            return "“{$ad}”: dosyanın içeriği uzantısıyla ({$ext}) uyuşmuyor; güvenlik nedeniyle kabul edilmedi.";
        }
        $tehlike = "“{$ad}”: dosya çalıştırılabilir içerik (makro/betik) barındırıyor; güvenlik nedeniyle kabul edilmedi.";
        if (str_starts_with($mime, 'image/') && @getimagesize($yol) === false) {
            return "“{$ad}”: geçerli bir resim dosyası değil.";
        }
        // resim içine gizlenmiş betik/HTML (polyglot) - metin dosyaları zaten düz metin olarak sunulur
        if (str_starts_with($mime, 'image/')) {
            $bas = (string) file_get_contents($yol, false, null, 0, 65536);
            if (preg_match('/<\?php|<script\b|<html\b|<svg\b|<iframe\b/i', $bas)) {
                return $tehlike;
            }
        }
        if ($ext === 'pdf') {
            $icerik = (string) file_get_contents($yol);
            if (preg_match('#/(JavaScript|JS|Launch|EmbeddedFile|RichMedia|XFA)\b#', $icerik)) {
                return $tehlike;
            }
        }
        if (in_array($ext, ['docx', 'xlsx', 'odt', 'ods'], true)) {
            $zip = new ZipArchive();
            if ($zip->open($yol) !== true) {
                return "“{$ad}”: dosya bozuk ya da geçerli bir belge değil.";
            }
            $belge = false;
            for ($i = 0; $i < $zip->numFiles; $i++) {
                $n = (string) $zip->getNameIndex($i);
                if (preg_match('#(^|/)(vbaProject\.bin|vbaData\.xml|activeX|Basic/|Scripts/)|\.(exe|dll|js|vbs|bat|cmd|ps1|scr|jar|hta|lnk)$#i', $n)) {
                    $zip->close();

                    return $tehlike;
                }
                if ($n === '[Content_Types].xml' || $n === 'mimetype') {
                    $belge = true;
                }
            }
            $zip->close();
            if (!$belge) {
                return "“{$ad}”: geçerli bir belge değil.";
            }
        }

        return null;
    }

    /** Ek listesi / önizleme penceresi için bilgi. */
    public static function bilgi(TicketMessageAttachment $a): array
    {
        $tur = self::GOSTER[$a->mime_type] ?? 'yok';
        $ext = strtolower(pathinfo((string) $a->filename, PATHINFO_EXTENSION));

        return [
            'ad' => (string) $a->filename,
            'boyut' => $a->filesize ? Number::fileSize((int) $a->filesize, 1) : '',
            'tur' => $tur,
            'etiket' => $ext !== '' ? strtoupper(mb_substr($ext, 0, 4)) : 'DOSYA',
            'goster' => $tur !== 'yok' ? route('yonetim.ek', $a) : null,
            'indir' => route('tickets.attachments.show', $a),
        ];
    }

    /** Ekranda önizleme: yalnızca güvenli türler, içerik türü zorlanmış ve yalıtılmış olarak. */
    public function goster(TicketMessageAttachment $attachment)
    {
        $tur = self::GOSTER[$attachment->mime_type] ?? null;
        $yol = $attachment->localPath;
        abort_if($tur === null || !is_file($yol), 404);

        $ad = str_replace(['"', "\r", "\n", '\\'], '', (string) $attachment->filename);
        $basliklar = [
            'X-Content-Type-Options' => 'nosniff',
            'Cache-Control' => 'private, max-age=600',
            'Content-Disposition' => 'inline; filename="' . addcslashes(\Illuminate\Support\Str::ascii($ad), '"') . '"; filename*=UTF-8\'\'' . rawurlencode($ad),
            'Referrer-Policy' => 'no-referrer',
        ];
        if ($tur !== 'pdf') {
            // PDF dışındaki her şey betik çalıştıramayan yalıtılmış bir belge olarak sunulur
            $basliklar['Content-Security-Policy'] = "default-src 'none'; img-src 'self'; media-src 'self'; style-src 'unsafe-inline'; sandbox";
        }

        if ($tur === 'metin') {
            $metin = (string) file_get_contents($yol, false, null, 0, 512 * 1024);
            if (!mb_check_encoding($metin, 'UTF-8')) {
                $metin = mb_convert_encoding($metin, 'UTF-8', 'Windows-1254');
            }

            return response($metin, 200, $basliklar + ['Content-Type' => 'text/plain; charset=utf-8']);
        }

        return response()->file($yol, $basliklar + ['Content-Type' => $attachment->mime_type]);
    }
}
