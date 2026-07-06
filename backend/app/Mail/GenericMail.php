<?php

namespace App\Mail;

use Illuminate\Bus\Queueable;
use Illuminate\Contracts\Queue\ShouldQueue;
use Illuminate\Mail\Mailable;
use Illuminate\Queue\SerializesModels;

/**
 * Single reusable Mailable for every transactional email in this phase (admin
 * stage/feed/abuse alerts, subscriber trial/payment/announcement/support
 * notices) -- the content differs but the delivery mechanism (Resend, queued,
 * plain layout) doesn't, so one parameterized class is used instead of a
 * near-identical Mailable per email type.
 */
class GenericMail extends Mailable implements ShouldQueue
{
    use Queueable, SerializesModels;

    /**
     * @param  array<int, string>  $lines
     */
    public function __construct(
        public string $subjectLine,
        public string $heading,
        public array $lines,
        public ?string $actionText = null,
        public ?string $actionUrl = null,
    ) {}

    public function build(): self
    {
        return $this->subject($this->subjectLine)
            ->view('emails.generic');
    }
}
