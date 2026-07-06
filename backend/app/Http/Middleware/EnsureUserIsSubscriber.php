<?php

namespace App\Http\Middleware;

use App\Models\Subscriber;
use Closure;
use Illuminate\Http\Request;
use Symfony\Component\HttpFoundation\Response;

/**
 * Sanctum resolves a token to its owning model via a polymorphic relation
 * regardless of which guard name authenticated the request, so a token issued
 * to an AdminUser would otherwise also pass `auth:subscriber`. This closes
 * that gap by rejecting anything that isn't actually a Subscriber.
 */
class EnsureUserIsSubscriber
{
    public function handle(Request $request, Closure $next): Response
    {
        if (! $request->user('subscriber') instanceof Subscriber) {
            return response()->json(['message' => 'Unauthenticated.'], 401);
        }

        return $next($request);
    }
}
