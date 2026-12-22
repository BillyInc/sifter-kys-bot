import time
from datetime import datetime, timedelta
from typing import List, Dict, Optional
import threading


class TwitterAPIKeyPool:
    """
    Manages multiple TwitterAPI.io API keys with rotation and failover
    
    Features:
    - Round-robin key rotation
    - Automatic failover when keys hit rate limits
    - Cooldown tracking for rate-limited keys
    - Thread-safe for concurrent requests
    """
    
    def __init__(self, api_keys: List[Dict[str, str]], cooldown_minutes: int = 15):
        """
        Initialize the API key pool
        
        Args:
            api_keys: List of dicts with format (see api_keys.load_api_keys):
                [
                    {'user_id': '<user id>', 'api_key': '<api key>', 'name': '<label>'},
                    ...
                ]
            cooldown_minutes: Minutes to wait before retrying rate-limited keys
        """
        self.all_keys = api_keys
        self.active_keys = list(api_keys)  # Keys ready to use
        self.rate_limited_keys = {}  # {api_key: cooldown_until_timestamp}
        self.failed_keys = []  # Keys with auth errors
        
        self.cooldown_minutes = cooldown_minutes
        self.current_index = 0
        self.lock = threading.Lock()
        
        self.stats = {
            'total_requests': 0,
            'successful_requests': 0,
            'rate_limit_hits': 0,
            'auth_failures': 0,
            'key_usage': {key['api_key']: 0 for key in api_keys}
        }
        
        print(f"[API POOL] Initialized with {len(api_keys)} keys")
        print(f"[API POOL] Cooldown period: {cooldown_minutes} minutes")
    
    
    def get_next_key(self) -> Optional[Dict[str, str]]:
        """
        Get the next available API key (thread-safe)
        
        Returns:
            Dict with key info, or None if no keys available
        """
        with self.lock:
            # First, check if any rate-limited keys have cooled down
            self._check_cooldowns()
            
            if not self.active_keys:
                print(f"[API POOL] ⚠️ No active keys available!")
                print(f"[API POOL]    Rate-limited: {len(self.rate_limited_keys)}")
                print(f"[API POOL]    Failed: {len(self.failed_keys)}")
                return None
            
            # Get next key (round-robin)
            key_info = self.active_keys[self.current_index % len(self.active_keys)]
            
            # Move to next key for next request
            self.current_index = (self.current_index + 1) % len(self.active_keys)
            
            # Track usage
            self.stats['total_requests'] += 1
            self.stats['key_usage'][key_info['api_key']] += 1
            
            return key_info
    
    
    def mark_rate_limited(self, api_key: str):
        """
        Mark a key as rate-limited and move to cooldown
        
        Args:
            api_key: The API key that hit rate limit
        """
        with self.lock:
            # Calculate cooldown until time
            cooldown_until = datetime.now() + timedelta(minutes=self.cooldown_minutes)
            
            # Remove from active keys
            self.active_keys = [k for k in self.active_keys if k['api_key'] != api_key]
            
            # Add to rate-limited with cooldown timestamp
            self.rate_limited_keys[api_key] = cooldown_until
            
            # Update stats
            self.stats['rate_limit_hits'] += 1
            
            key_name = next((k['name'] for k in self.all_keys if k['api_key'] == api_key), 'Unknown')
            
            print(f"[API POOL] ⏸️  Key rate-limited: {key_name}")
            print(f"[API POOL]    Cooldown until: {cooldown_until.strftime('%H:%M:%S')}")
            print(f"[API POOL]    Active keys remaining: {len(self.active_keys)}")
    
    
    def mark_failed(self, api_key: str):
        """
        Mark a key as permanently failed (auth error)
        
        Args:
            api_key: The API key that failed authentication
        """
        with self.lock:
            # Remove from active keys
            self.active_keys = [k for k in self.active_keys if k['api_key'] != api_key]
            
            # Add to failed keys
            failed_key_info = next((k for k in self.all_keys if k['api_key'] == api_key), None)
            if failed_key_info and failed_key_info not in self.failed_keys:
                self.failed_keys.append(failed_key_info)
            
            # Update stats
            self.stats['auth_failures'] += 1
            
            key_name = next((k['name'] for k in self.all_keys if k['api_key'] == api_key), 'Unknown')
            
            print(f"[API POOL] ❌ Key failed (auth error): {key_name}")
            print(f"[API POOL]    Active keys remaining: {len(self.active_keys)}")
    
    
    def mark_success(self, api_key: str):
        """
        Mark a successful request (for stats tracking)
        
        Args:
            api_key: The API key that succeeded
        """
        with self.lock:
            self.stats['successful_requests'] += 1
    
    
    def _check_cooldowns(self):
        """
        Internal: Check if any rate-limited keys have cooled down
        """
        now = datetime.now()
        recovered_keys = []
        
        for api_key, cooldown_until in list(self.rate_limited_keys.items()):
            if now >= cooldown_until:
                # Cooldown expired, restore to active pool
                key_info = next((k for k in self.all_keys if k['api_key'] == api_key), None)
                
                if key_info:
                    self.active_keys.append(key_info)
                    recovered_keys.append(key_info['name'])
                
                del self.rate_limited_keys[api_key]
        
        if recovered_keys:
            print(f"[API POOL] ✅ Keys recovered from cooldown: {', '.join(recovered_keys)}")
    
    
    def get_status(self) -> Dict:
        """
        Get current pool status
        
        Returns:
            Dictionary with pool statistics
        """
        with self.lock:
            return {
                'total_keys': len(self.all_keys),
                'active_keys': len(self.active_keys),
                'rate_limited_keys': len(self.rate_limited_keys),
                'failed_keys': len(self.failed_keys),
                'stats': {
                    'total_requests': self.stats['total_requests'],
                    'successful_requests': self.stats['successful_requests'],
                    'rate_limit_hits': self.stats['rate_limit_hits'],
                    'auth_failures': self.stats['auth_failures'],
                    'success_rate': round(
                        (self.stats['successful_requests'] / self.stats['total_requests'] * 100) 
                        if self.stats['total_requests'] > 0 else 0, 
                        2
                    )
                }
            }
    
    
    def print_status(self):
        """Print formatted status report"""
        status = self.get_status()
        
        print(f"\n{'='*80}")
        print(f"API KEY POOL STATUS")
        print(f"{'='*80}")
        print(f"Total Keys: {status['total_keys']}")
        print(f"Active: {status['active_keys']} | Rate-Limited: {status['rate_limited_keys']} | Failed: {status['failed_keys']}")
        print(f"\nRequest Stats:")
        print(f"  Total: {status['stats']['total_requests']}")
        print(f"  Successful: {status['stats']['successful_requests']}")
        print(f"  Rate Limits Hit: {status['stats']['rate_limit_hits']}")
        print(f"  Auth Failures: {status['stats']['auth_failures']}")
        print(f"  Success Rate: {status['stats']['success_rate']}%")
        print(f"{'='*80}\n")
    
    
    def get_top_used_keys(self, top_n: int = 5) -> List[Dict]:
        """
        Get the most-used keys
        
        Args:
            top_n: Number of top keys to return
        
        Returns:
            List of dicts with key info and usage count
        """
        with self.lock:
            usage_list = []
            
            for key_info in self.all_keys:
                api_key = key_info['api_key']
                usage_count = self.stats['key_usage'].get(api_key, 0)
                
                usage_list.append({
                    'name': key_info['name'],
                    'user_id': key_info['user_id'],
                    'usage_count': usage_count
                })
            
            # Sort by usage
            usage_list.sort(key=lambda x: x['usage_count'], reverse=True)
            
            return usage_list[:top_n]


# Example usage
if __name__ == "__main__":
    # Keys come from the TWITTERAPI_IO_KEYS environment variable.
    from dotenv import load_dotenv
    if __package__:
        from .api_keys import NOT_CONFIGURED_MESSAGE, load_api_keys
    else:
        from api_keys import NOT_CONFIGURED_MESSAGE, load_api_keys

    load_dotenv()
    all_api_keys = load_api_keys()
    if not all_api_keys:
        raise SystemExit(NOT_CONFIGURED_MESSAGE)
    
    # Initialize pool with all 23 keys
    pool = TwitterAPIKeyPool(all_api_keys)
    
    print(f"\n✅ API Key Pool initialized with {len(all_api_keys)} keys\n")
    
    # Simulate requests
    for i in range(10):
        key = pool.get_next_key()
        if key:
            print(f"Request {i+1}: Using {key['name']}")
            
            # Simulate occasional rate limit
            if i == 5:
                pool.mark_rate_limited(key['api_key'])
            else:
                pool.mark_success(key['api_key'])
    
    # Print status
    pool.print_status()