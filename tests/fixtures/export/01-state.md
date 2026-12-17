# State

State is data a component remembers. [▶ 2:05](https://video.test/a?t=125)

## Updating state

Call the setter; never assign. \<script>alert(1)\</script> [▶ 1:02:05](https://video.test/b?t=3725)

```js
setCount(count + 1); // {t}`not a reference`
:::pitfall not a block
```

> **Common mistake: Mutating state**
>
> Assigning to `count` changes nothing on screen.
>
> ```js
> count = count + 1;
> ```


> **Deep dive: Batching**
>
> Updates in one handler are applied together.

**Mind map**

- State
  - Updating state

---

**Source videos**

- [Lesson A](https://video.test/a), Channel, published 2026-01-05
- [Lesson B \<b\>](https://video.test/b)

*Generated on 2026-11-11 with vid2book 0.0.0. This document was generated automatically from the videos listed here. It can contain mistakes; the timestamp links lead to the original explanation.*
