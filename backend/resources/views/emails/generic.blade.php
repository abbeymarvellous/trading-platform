<!DOCTYPE html>
<html>
<body style="font-family: sans-serif; color: #1a1a1a; max-width: 560px; margin: 0 auto;">
    <h2>{{ $heading }}</h2>

    @foreach ($lines as $line)
        <p>{{ $line }}</p>
    @endforeach

    @if ($actionText && $actionUrl)
        <p>
            <a href="{{ $actionUrl }}" style="background:#111827;color:#fff;padding:10px 16px;border-radius:6px;text-decoration:none;">
                {{ $actionText }}
            </a>
        </p>
    @endif

    <p style="color:#6b7280;font-size:12px;">{{ config('app.name') }}</p>
</body>
</html>
