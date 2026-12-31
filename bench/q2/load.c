// One blocking loopback socket per thread. Check every response body against
// a prevalidated fixture. Only the HTTP Date and other headers may vary.
#define _GNU_SOURCE
#include <arpa/inet.h>
#include <assert.h>
#include <netinet/tcp.h>
#include <pthread.h>
#include <stdatomic.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>

enum { N=32, CAP=2*1024*1024, BINS=100001 };
typedef struct { uint32_t qlen, len; char *q, *body; } Item;
typedef struct { uint64_t count, bytes, max, hist[BINS]; } Stats;
static Stats stats[N];
static Item items[256];
static pthread_barrier_t ready;
static _Atomic int failed;
static uint64_t start, end, cpu, duration;
static uint32_t port, http, size, seed;

static uint64_t clock_ns(clockid_t id) {
    struct timespec t;
    assert(!clock_gettime(id,&t));
    return t.tv_sec*1000000000ULL+t.tv_nsec;
}

static int exchange(int fd, Item *i, char *buf) {
    if (send(fd,i->q,i->qlen,MSG_NOSIGNAL)!=i->qlen) return 1;
    size_t n=0, prefix=0;
    do {
        ssize_t got=recv(fd,buf+n,CAP-n,0);
        if (got<=0) return 2;
        n+=got;
        buf[n]=0;
        if (http && !prefix) {
            char *p=strstr(buf,"\r\n\r\n");
            if (!p) continue;
            prefix=p+4-buf;
            char *l=strcasestr(buf,"\r\ncontent-length:");
            if (strncmp(buf,"HTTP/1.1 200 ",13) || !l || l>p ||
                strtoul(l+17,NULL,10)!=i->len) return 3;
        }
        if (!http && buf[n-1]=='\n') break;
    } while ((http && !prefix) || n<prefix+i->len);
    if (n!=prefix+i->len || memcmp(buf+prefix,i->body,i->len)) return 4;
    return 0;
}

static void *worker(void *arg) {
    size_t id=(size_t)arg;
    Stats *s=stats+id;
    char *buf=malloc(CAP+1);
    int fd=socket(AF_INET,SOCK_STREAM,0), one=1;
    struct timeval limit={5,0};
    struct sockaddr_in addr={.sin_family=AF_INET,.sin_port=htons(port),
                             .sin_addr.s_addr=htonl(INADDR_LOOPBACK)};
    assert(fd>=0 && buf);
    assert(!setsockopt(fd,IPPROTO_TCP,TCP_NODELAY,&one,sizeof(one)));
    assert(!setsockopt(fd,SOL_SOCKET,SO_RCVTIMEO,&limit,sizeof(limit)));
    assert(!connect(fd,(struct sockaddr *)&addr,sizeof(addr)));
    if (!http) {
        char hello[]="{\"id\":0,\"method\":\"server.version\",\"params\":[\"q2\",\"1.4\"]}\n";
        assert(send(fd,hello,strlen(hello),MSG_NOSIGNAL)==(ssize_t)strlen(hello));
        size_t used=0;
        do {
            ssize_t n=recv(fd,buf+used,CAP-used,0);
            assert(n>0);
            used+=n;
        } while (buf[used-1]!='\n');
        buf[used]=0;
        assert(strstr(buf,"\"result\"") && strstr(buf,"\"1.4\""));
    }
    // Warm every object, then exercise the connection with another 32 reads.
    for (unsigned j=0;j<size+32 && !failed;j++) {
        int err=exchange(fd,items+((j+id)%size),buf);
        if (err) failed=err;
    }
    pthread_barrier_wait(&ready);
    pthread_barrier_wait(&ready);
    uint32_t state=seed+id+1;
    while (!failed) {
        state^=state<<13;state^=state>>17;state^=state<<5;
        Item *i=items+(state%size);
        uint64_t a=clock_ns(CLOCK_MONOTONIC);
        if (a>=end) break;
        int err=exchange(fd,i,buf);
        uint64_t b=clock_ns(CLOCK_MONOTONIC);
        if (err) {failed=err;break;}
        if (b>end) break;
        uint64_t ns=b-a, us=(ns+999)/1000;
        s->hist[us<BINS?us:BINS-1]++;
        if (ns>s->max) s->max=ns;
        s->count++;
        s->bytes+=i->len;
    }
    close(fd);
    free(buf);
    return NULL;
}

static uint32_t number(void) {
    uint32_t n;
    assert(fread(&n,4,1,stdin)==1);
    return n;
}

int main(int argc,char **argv) {
    assert(argc==3);
    duration=strtoull(argv[1],NULL,10)*1000000000ULL;
    seed=strtoul(argv[2],NULL,10);
    port=number();http=number();size=number();
    assert(size && size<=256 && duration && port<=65535);
    for (unsigned j=0;j<size;j++) {
        Item *i=items+j;
        i->qlen=number();i->len=number();
        assert(i->qlen && i->qlen<8192 && i->len && i->len<CAP-8192);
        i->q=malloc(i->qlen);i->body=malloc(i->len);
        assert(fread(i->q,i->qlen,1,stdin)==1 && fread(i->body,i->len,1,stdin)==1);
    }
    pthread_t threads[N];
    pthread_barrier_init(&ready,NULL,N+1);
    for (size_t j=0;j<N;j++) assert(!pthread_create(&threads[j],NULL,worker,(void*)j));
    pthread_barrier_wait(&ready);
    cpu=clock_ns(CLOCK_PROCESS_CPUTIME_ID);
    start=clock_ns(CLOCK_MONOTONIC);end=start+duration;
    pthread_barrier_wait(&ready);
    Stats total={0};
    for (int j=0;j<N;j++) {
        pthread_join(threads[j],NULL);
        total.count+=stats[j].count;
        total.bytes+=stats[j].bytes;
        if (stats[j].max>total.max) total.max=stats[j].max;
    }
    double cores=(clock_ns(CLOCK_PROCESS_CPUTIME_ID)-cpu)/(double)duration;
    double elapsed=(clock_ns(CLOCK_MONOTONIC)-start)/1e9;
    printf("{\"error\":%d,\"count\":%lu,\"bytes\":%lu,\"max_ns\":%lu,\"client_cores\":%.5f,\"elapsed\":%.6f,\"threads\":[",
           (int)failed,total.count,total.bytes,total.max,cores,elapsed);
    for (int j=0;j<N;j++) {
        printf("%s%lu",j?",":"",stats[j].count);
        for (int k=0;k<BINS;k++) total.hist[k]+=stats[j].hist[k];
    }
    printf("],\"us\":[");
    int comma=0;
    for (int k=0;k<BINS;k++) if (total.hist[k]) {
        printf("%s[%d,%lu]",comma?",":"",k,total.hist[k]);
        comma=1;
    }
    puts("]}");
    return failed?1:0;
}
